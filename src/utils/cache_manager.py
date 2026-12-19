import hashlib
import json
import os
import re
import shutil
import httpx
from datetime import datetime


AUDIO_EXTENSIONS = (".mp3", ".wav", ".m4a", ".wma", ".ogg", ".flac")


class CacheManager:
    def __init__(self, project_root):
        self.project_root = project_root
        self.downloads_dir = os.path.join(project_root, "downloads")
        self.cache_file = os.path.join(project_root, "cache.json")

        os.makedirs(self.downloads_dir, exist_ok=True)
        if not os.path.exists(self.cache_file):
            self._init_cache_file()

        # 초기화 시 실제 폴더와 캐시 동기화 수행
        self._sync_cache_with_directory()

    @staticmethod
    def _norm_path(path):
        if not path:
            return ""
        return os.path.normcase(os.path.normpath(os.path.abspath(path)))

    def _is_inside_downloads(self, path):
        if not path:
            return False
        norm_downloads = self._norm_path(self.downloads_dir)
        norm_target = self._norm_path(path)
        return norm_target != norm_downloads and norm_target.startswith(norm_downloads + os.sep)

    def _sync_cache_with_directory(self):
        """다운로드 폴더에 실제로는 존재하지만 캐시(cache.json)에서 누락된 프로젝트를 자동 복구합니다."""
        cache = self._load_cache()
        cached_paths = {
            self._norm_path(v.get("project_folder", ""))
            for v in cache.get("videos", [])
            if v.get("project_folder")
        }

        needs_save = False
        for folder_name in os.listdir(self.downloads_dir):
            folder_path = os.path.normpath(os.path.join(self.downloads_dir, folder_name))
            if os.path.isdir(folder_path) and self._norm_path(folder_path) not in cached_paths:
                # 고아 폴더(캐시에 없는 폴더) 발견 시 내부 파일 검사
                entries = os.listdir(folder_path)
                audio_files = [f for f in entries if f.lower().endswith(AUDIO_EXTENSIONS)]
                lrc_files = [f for f in entries if f.lower().endswith(".lrc")]
                thumb_file = "thumbnail.jpg" if "thumbnail.jpg" in entries else ""

                if audio_files:
                    display_title = folder_name
                    audio_path = os.path.join(folder_path, audio_files[0])
                    lyrics_path = os.path.join(folder_path, lrc_files[0]) if lrc_files else ""
                    video_id = hashlib.md5(self._norm_path(folder_path).encode("utf-8")).hexdigest()[:11]

                    recovered_entry = {
                        "video_id": video_id,
                        "url": "recovered_local_folder",
                        "original_title": display_title,
                        "display_title": display_title,
                        "project_folder": folder_path,
                        "audio_path": audio_path,
                        "lyrics_path": lyrics_path,
                        "downloaded_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    }
                    if thumb_file:
                        recovered_entry["thumbnail_path"] = os.path.join(folder_path, thumb_file)

                    cache["videos"].append(recovered_entry)
                    cached_paths.add(self._norm_path(folder_path))
                    needs_save = True

        if needs_save:
            self._save_cache(cache)

    def _init_cache_file(self):
        with open(self.cache_file, "w", encoding="utf-8") as f:
            json.dump({"videos": []}, f, ensure_ascii=False, indent=2)

    def _load_cache(self):
        try:
            with open(self.cache_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict) and isinstance(data.get("videos"), list):
                    return data
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        self._init_cache_file()
        return {"videos": []}

    def _save_cache(self, cache_data):
        temp_path = self.cache_file + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(cache_data, f, ensure_ascii=False, indent=2)
        os.replace(temp_path, self.cache_file)

    def _get_safe_filename(self, name, max_length=100):
        """파일/폴더 이름으로 사용하기 안전한 문자열 반환 (Windows 경로 제약 대응)"""
        if not name:
            return ""
        cleaned = "".join(c for c in name if c.isalnum() or c in (" ", "-", "_", "(", ")"))
        cleaned = re.sub(r"\s+", " ", cleaned).strip().rstrip(".")
        if len(cleaned) > max_length:
            cleaned = cleaned[:max_length].strip().rstrip(".")
        return cleaned

    def check_duplicate_by_url(self, url):
        """URL(또는 로컬 경로)을 기반으로 중복된 비디오가 있는지 확인"""
        if not url:
            return None
        cache = self._load_cache()
        is_local = os.path.isfile(url)
        norm_input = self._norm_path(url) if is_local else url.strip()
        for video in cache["videos"]:
            v_url = (video.get("url") or "").strip()
            if not v_url:
                continue
            if is_local and os.path.isfile(v_url):
                if self._norm_path(v_url) == norm_input:
                    return video
            elif v_url == norm_input:
                return video
        return None

    def check_duplicate(self, url, video_id=None):
        """video_id 또는 URL을 기반으로 중복된 프로젝트가 있는지 확인"""
        if video_id:
            by_id = self.get_video_by_id(video_id)
            if by_id:
                return by_id
        return self.check_duplicate_by_url(url)

    def _is_folder_shared(self, cache, folder_path, exclude_video_id):
        target_norm = self._norm_path(folder_path)
        if not target_norm:
            return False
        for v in cache.get("videos", []):
            if v.get("video_id") == exclude_video_id:
                continue
            v_folder = v.get("project_folder")
            if not v_folder and v.get("audio_path"):
                v_folder = os.path.dirname(v.get("audio_path"))
            if v_folder and self._norm_path(v_folder) == target_norm:
                return True
        return False

    def add_video_to_cache(self, video_id, url, original_title, display_title, temp_audio_path, thumbnail_url=None):
        """새로운 비디오 항목을 캐시에 추가(또는 기존 동일 video_id 덮어쓰기)하고 파일을 정리"""
        cache = self._load_cache()

        existing_entry = next((v for v in cache["videos"] if v.get("video_id") == video_id), None)

        safe_display_title = self._get_safe_filename(display_title) or self._get_safe_filename(video_id) or "untitled_project"

        # 동일 video_id 덮어쓰기이며, 기존 폴더가 존재하고 다른 프로젝트와 공유되지 않은 경우 기존 폴더 재사용
        reuse_folder = None
        if existing_entry:
            existing_folder = existing_entry.get("project_folder")
            if (
                existing_folder
                and os.path.isdir(existing_folder)
                and self._is_inside_downloads(existing_folder)
                and not self._is_folder_shared(cache, existing_folder, exclude_video_id=video_id)
            ):
                reuse_folder = existing_folder

        if reuse_folder:
            project_folder = reuse_folder
        else:
            project_folder = os.path.join(self.downloads_dir, safe_display_title)
            counter = 1
            base_folder = project_folder
            while os.path.exists(project_folder):
                project_folder = f"{base_folder} ({counter})"
                counter += 1
            os.makedirs(project_folder, exist_ok=True)

        # 오디오 원본 확장자 보존
        audio_ext = os.path.splitext(temp_audio_path)[1].lower() if temp_audio_path else ".mp3"
        if not audio_ext or audio_ext not in AUDIO_EXTENSIONS:
            audio_ext = ".mp3"

        audio_filename = f"{safe_display_title}{audio_ext}"
        lyrics_filename = f"{safe_display_title}.lrc"
        final_audio_path = os.path.join(project_folder, audio_filename)
        final_lyrics_path = os.path.join(project_folder, lyrics_filename)

        # 임시 오디오 파일을 프로젝트 폴더로 복사 (동일 파일 복사 시 SameFileError 방지)
        if temp_audio_path and os.path.exists(temp_audio_path):
            if self._norm_path(temp_audio_path) != self._norm_path(final_audio_path):
                shutil.copy2(temp_audio_path, final_audio_path)

        # 기존 가사 파일 경로가 다른 이름이었다면 정리
        if existing_entry and reuse_folder:
            old_lyrics = existing_entry.get("lyrics_path", "")
            if old_lyrics and os.path.exists(old_lyrics) and self._norm_path(old_lyrics) != self._norm_path(final_lyrics_path):
                try:
                    os.remove(old_lyrics)
                except OSError:
                    pass

        # 빈 가사 파일 생성 (extractor.py가 직후에 추출된 가사로 채움)
        with open(final_lyrics_path, "w", encoding="utf-8") as f:
            f.write("")

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        downloaded_at = existing_entry.get("downloaded_at", now_str) if existing_entry else now_str

        # 캐시에서 기존 항목 제거 (동일 video_id가 있다면)
        cache["videos"] = [v for v in cache["videos"] if v.get("video_id") != video_id]

        new_video_entry = {
            "video_id": video_id,
            "url": url,
            "original_title": original_title,
            "display_title": display_title,
            "project_folder": project_folder,
            "audio_path": final_audio_path,
            "lyrics_path": final_lyrics_path,
            "downloaded_at": downloaded_at,
            "updated_at": now_str,
        }

        # 썸네일 다운로드 및 추가 (이미 폴더에 있으면 실패 시 기존 썸네일 유지)
        thumbnail_path = os.path.join(project_folder, "thumbnail.jpg")
        if thumbnail_url:
            try:
                with httpx.Client() as client:
                    response = client.get(thumbnail_url, timeout=15)
                    response.raise_for_status()
                    with open(thumbnail_path, "wb") as f:
                        f.write(response.content)
                    new_video_entry["thumbnail_path"] = thumbnail_path
            except (httpx.RequestError, httpx.HTTPStatusError) as e:
                print(f"썸네일 다운로드 실패: {e}")
            except Exception as e:
                print(f"썸네일 저장 중 알 수 없는 오류: {e}")

        if "thumbnail_path" not in new_video_entry and os.path.exists(thumbnail_path):
            new_video_entry["thumbnail_path"] = thumbnail_path

        cache["videos"].append(new_video_entry)
        self._save_cache(cache)
        return new_video_entry

    def rename_project(self, video_id, new_display_name):
        """프로젝트 이름(폴더 및 파일) 및 캐시 정보 변경 (하위 호환성 및 공유 폴더 안전 분리 지원)"""
        cache = self._load_cache()
        video_to_update = None
        video_index = -1

        for i, v in enumerate(cache["videos"]):
            if v.get("video_id") == video_id:
                video_to_update = v
                video_index = i
                break

        if not video_to_update:
            return False, "비디오를 찾을 수 없습니다."

        old_folder = video_to_update.get("project_folder")
        old_audio_path = video_to_update.get("audio_path")
        old_lyrics_path = video_to_update.get("lyrics_path")
        current_display_name = video_to_update.get("display_title", video_to_update.get("title", ""))

        if not old_folder:
            if old_audio_path and os.path.exists(old_audio_path):
                old_folder = os.path.dirname(old_audio_path)
            else:
                return False, "오래된 프로젝트 파일 경로를 찾을 수 없어 변경할 수 없습니다."

        if not os.path.isdir(old_folder):
            return False, f"프로젝트 폴더를 찾을 수 없습니다: {old_folder}"

        safe_new_name = self._get_safe_filename(new_display_name)
        if not safe_new_name:
            return False, "폴더/파일명으로 사용할 수 있는 유효한 문자가 포함되어 있지 않습니다."

        new_folder = os.path.join(self.downloads_dir, safe_new_name)

        if self._norm_path(old_folder) == self._norm_path(new_folder):
            # 폴더 이름은 동일하고 표시 이름(대소문자/특수문자 등)만 변경하는 경우
            cache["videos"][video_index]["display_title"] = new_display_name
            cache["videos"][video_index]["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._save_cache(cache)
            return True, "표시 이름이 업데이트되었습니다."

        if os.path.exists(new_folder):
            return False, "같은 이름의 프로젝트가 이미 존재합니다."

        # 기존 파일명 및 실제 오디오 확장자 파악
        old_audio_filename = os.path.basename(old_audio_path) if old_audio_path else "audio.mp3"
        old_lyrics_filename = os.path.basename(old_lyrics_path) if old_lyrics_path else "lyrics.lrc"

        safe_old_display_name = self._get_safe_filename(current_display_name)
        audio_ext = os.path.splitext(old_audio_filename)[1].lower() or ".mp3"
        if not os.path.exists(os.path.join(old_folder, old_audio_filename)) and safe_old_display_name:
            for ext in AUDIO_EXTENSIONS:
                candidate = f"{safe_old_display_name}{ext}"
                if os.path.exists(os.path.join(old_folder, candidate)):
                    old_audio_filename = candidate
                    audio_ext = ext
                    break

        expected_old_lyrics = f"{safe_old_display_name}.lrc"
        if not os.path.exists(os.path.join(old_folder, old_lyrics_filename)) and os.path.exists(os.path.join(old_folder, expected_old_lyrics)):
            old_lyrics_filename = expected_old_lyrics

        folder_is_shared = self._is_folder_shared(cache, old_folder, exclude_video_id=video_id)
        moved_folder = False
        renamed_audio = False

        try:
            # 1. 다른 프로젝트와 폴더를 공유 중이면 안전하게 복사해 분리, 아니면 이동
            if folder_is_shared:
                shutil.copytree(old_folder, new_folder)
            else:
                shutil.move(old_folder, new_folder)
                moved_folder = True

            # 2. 파일 이름 변경 (원본 오디오 확장자 유지)
            temp_audio_path = os.path.join(new_folder, old_audio_filename)
            temp_lyrics_path = os.path.join(new_folder, old_lyrics_filename)

            new_audio_path = os.path.join(new_folder, f"{safe_new_name}{audio_ext}")
            new_lyrics_path = os.path.join(new_folder, f"{safe_new_name}.lrc")

            if os.path.exists(temp_audio_path) and self._norm_path(temp_audio_path) != self._norm_path(new_audio_path):
                os.rename(temp_audio_path, new_audio_path)
                renamed_audio = True
            if os.path.exists(temp_lyrics_path) and self._norm_path(temp_lyrics_path) != self._norm_path(new_lyrics_path):
                os.rename(temp_lyrics_path, new_lyrics_path)

            # 3. 캐시 정보 업데이트 (thumbnail_path 포함)
            video_to_update["display_title"] = new_display_name
            video_to_update["project_folder"] = new_folder
            video_to_update["audio_path"] = new_audio_path
            video_to_update["lyrics_path"] = new_lyrics_path
            video_to_update["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            new_thumb_path = os.path.join(new_folder, "thumbnail.jpg")
            if os.path.exists(new_thumb_path):
                video_to_update["thumbnail_path"] = new_thumb_path
            elif "thumbnail_path" in video_to_update:
                del video_to_update["thumbnail_path"]

            if "title" in video_to_update:
                del video_to_update["title"]

            cache["videos"][video_index] = video_to_update
            self._save_cache(cache)
            return True, "이름이 성공적으로 변경되었습니다."

        except Exception as e:
            # 롤백 시도
            try:
                if folder_is_shared:
                    if os.path.exists(new_folder):
                        shutil.rmtree(new_folder, ignore_errors=True)
                elif moved_folder and os.path.exists(new_folder) and not os.path.exists(old_folder):
                    if renamed_audio:
                        cur_audio = os.path.join(new_folder, f"{safe_new_name}{audio_ext}")
                        orig_audio = os.path.join(new_folder, old_audio_filename)
                        if os.path.exists(cur_audio):
                            os.rename(cur_audio, orig_audio)
                    shutil.move(new_folder, old_folder)
            except Exception:
                pass
            return False, f"이름 변경 중 오류 발생: {e}"

    def get_all_cached_videos(self):
        cache = self._load_cache()
        videos = cache.get("videos", [])
        return sorted(videos, key=lambda x: x.get("updated_at", x.get("downloaded_at", "")), reverse=True)

    def update_lyrics_file(self, video_id, new_lyrics_content):
        cache = self._load_cache()
        for video in cache["videos"]:
            if video.get("video_id") == video_id:
                lyrics_path = video.get("lyrics_path", "")
                if lyrics_path and os.path.exists(os.path.dirname(lyrics_path)):
                    with open(lyrics_path, "w", encoding="utf-8") as f:
                        f.write(new_lyrics_content)
                    video["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    self._save_cache(cache)
                    return True
        return False

    def get_video_by_id(self, video_id):
        """video_id로 비디오 정보 가져오기"""
        cache = self._load_cache()
        for video in cache["videos"]:
            if video.get("video_id") == video_id:
                return video
        return None

    def delete_project(self, video_id):
        cache = self._load_cache()
        target_video = None
        for v in cache.get("videos", []):
            if v.get("video_id") == video_id:
                target_video = v
                break

        if not target_video:
            return False, "캐시에서 프로젝트를 찾을 수 없습니다."

        project_dir = target_video.get("project_folder", "")
        if not project_dir:
            audio_path = target_video.get("audio_path", "")
            lyrics_path = target_video.get("lyrics_path", "")
            if audio_path:
                project_dir = os.path.dirname(audio_path)
            elif lyrics_path:
                project_dir = os.path.dirname(lyrics_path)

        # 다른 프로젝트가 동일 폴더를 참조하지 않고, downloads 내부 폴더일 때만 안전 삭제
        if (
            project_dir
            and os.path.isdir(project_dir)
            and self._is_inside_downloads(project_dir)
            and not self._is_folder_shared(cache, project_dir, exclude_video_id=video_id)
        ):
            try:
                shutil.rmtree(project_dir, ignore_errors=True)
            except Exception as e:
                print(f"[ERROR] 삭제 실패: {e}")

        cache["videos"] = [v for v in cache.get("videos", []) if v.get("video_id") != video_id]
        self._save_cache(cache)
        return True, "삭제 성공"
