import json
import os
import shutil
import httpx
from datetime import datetime
from pathlib import Path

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
    
    def _sync_cache_with_directory(self):
        """다운로드 폴더에 실제로는 존재하지만 캐시(cache.json)에서 누락된 프로젝트를 자동 복구합니다."""
        cache = self._load_cache()
        cached_paths = [os.path.normpath(v.get("project_folder", "")) for v in cache.get("videos", [])]
        
        needs_save = False
        for folder_name in os.listdir(self.downloads_dir):
            folder_path = os.path.normpath(os.path.join(self.downloads_dir, folder_name))
            if os.path.isdir(folder_path) and folder_path not in cached_paths:
                # 고아 폴더(캐시에 없는 폴더) 발견 시 내부 파일 검사
                mp3_files = [f for f in os.listdir(folder_path) if f.endswith(".mp3")]
                lrc_files = [f for f in os.listdir(folder_path) if f.endswith(".lrc")]
                
                if mp3_files:
                    # 복구 가능한 프로젝트로 간주하여 캐시에 새로 추가
                    display_title = folder_name
                    audio_path = os.path.join(folder_path, mp3_files[0])
                    lyrics_path = os.path.join(folder_path, lrc_files[0]) if lrc_files else ""
                    
                    import hashlib
                    # 복구된 항목을 위한 임시 비디오 ID 생성
                    video_id = hashlib.md5(folder_path.encode('utf-8')).hexdigest()[:11]
                    
                    recovered_entry = {
                        "video_id": video_id,
                        "url": "recovered_local_folder",
                        "original_title": display_title,
                        "display_title": display_title,
                        "project_folder": folder_path,
                        "audio_path": audio_path,
                        "lyrics_path": lyrics_path,
                        "downloaded_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    }
                    cache["videos"].append(recovered_entry)
                    needs_save = True
                    
        if needs_save:
            self._save_cache(cache)

    def _init_cache_file(self):
        with open(self.cache_file, 'w', encoding='utf-8') as f:
            json.dump({"videos": []}, f, ensure_ascii=False, indent=2)
    
    def _load_cache(self):
        try:
            with open(self.cache_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            self._init_cache_file()
            return {"videos": []}
    
    def _save_cache(self, cache_data):
        with open(self.cache_file, 'w', encoding='utf-8') as f:
            json.dump(cache_data, f, ensure_ascii=False, indent=2)

    def _get_safe_filename(self, name):
        """파일/폴더 이름으로 사용하기 안전한 문자열 반환"""
        return "".join(c for c in name if c.isalnum() or c in (' ', '-', '_', '()')).strip()

    def check_duplicate_by_url(self, url):
        """URL을 기반으로 중복된 비디오가 있는지 확인"""
        cache = self._load_cache()
        for video in cache["videos"]:
            if video.get("url") == url:
                return video
        return None

    def add_video_to_cache(self, video_id, url, original_title, display_title, temp_audio_path, thumbnail_url=None):
        """새로운 비디오 항목을 캐시에 추가하고 파일을 정리"""
        cache = self._load_cache()
        
        # 안전한 폴더 이름 생성
        safe_display_title = self._get_safe_filename(display_title)
        project_folder = os.path.join(self.downloads_dir, safe_display_title)
        
        # 동일한 이름의 폴더가 이미 있는지 확인하여 중복 방지 고유 접미사 부여 (데이터 동시 삭제 및 덮어쓰기 유실 버그 해결)
        counter = 1
        base_folder = project_folder
        base_title = safe_display_title
        while os.path.exists(project_folder):
            safe_display_title = f"{base_title} ({counter})"
            project_folder = f"{base_folder} ({counter})"
            counter += 1
            
        os.makedirs(project_folder, exist_ok=True)

        # 파일 경로 설정
        audio_filename = f"{self._get_safe_filename(display_title)}.mp3"
        lyrics_filename = f"{self._get_safe_filename(display_title)}.lrc"
        final_audio_path = os.path.join(project_folder, audio_filename)
        final_lyrics_path = os.path.join(project_folder, lyrics_filename)

        # 임시 오디오 파일을 프로젝트 폴더로 이동/복사 (동일 파일 복사 시 SameFileError 방지)
        if os.path.exists(temp_audio_path):
            if os.path.abspath(temp_audio_path) != os.path.abspath(final_audio_path):
                shutil.copy(temp_audio_path, final_audio_path)

        # 빈 가사 파일 생성 (placeholder 없이 비워둠)
        with open(final_lyrics_path, 'w', encoding='utf-8') as f:
            f.write("")

        # 캐시에서 기존 항목 제거 (동일 video_id가 있다면)
        cache["videos"] = [v for v in cache["videos"] if v["video_id"] != video_id]

        # 새 항목 추가
        new_video_entry = {
            "video_id": video_id,
            "url": url,
            "original_title": original_title,
            "display_title": display_title,
            "project_folder": project_folder,
            "audio_path": final_audio_path,
            "lyrics_path": final_lyrics_path,
            "downloaded_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }

        # 썸네일 다운로드 및 추가
        if thumbnail_url:
            thumbnail_filename = "thumbnail.jpg"
            thumbnail_path = os.path.join(project_folder, thumbnail_filename)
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

        cache["videos"].append(new_video_entry)
        
        self._save_cache(cache)
        return new_video_entry

    def rename_project(self, video_id, new_display_name):
        """프로젝트 이름(폴더 및 파일) 및 캐시 정보 변경 (하위 호환성 지원)"""
        cache = self._load_cache()
        video_to_update = None
        video_index = -1

        for i, v in enumerate(cache["videos"]):
            if v["video_id"] == video_id:
                video_to_update = v
                video_index = i
                break
        
        if not video_to_update:
            return False, "비디오를 찾을 수 없습니다."

        # --- 하위 호환성 처리 ---
        old_folder = video_to_update.get("project_folder")
        old_audio_path = video_to_update.get("audio_path")
        old_lyrics_path = video_to_update.get("lyrics_path")
        current_display_name = video_to_update.get("display_title", video_to_update.get("title"))

        if not old_folder:
            if old_audio_path and os.path.exists(old_audio_path):
                old_folder = os.path.dirname(old_audio_path)
            else:
                return False, "오래된 프로젝트 파일 경로를 찾을 수 없어 변경할 수 없습니다."

        if not os.path.isdir(old_folder):
             return False, f"프로젝트 폴더를 찾을 수 없습니다: {old_folder}"
        # --- 종료 ---

        safe_new_name = self._get_safe_filename(new_display_name)
        new_folder = os.path.join(self.downloads_dir, safe_new_name)

        if old_folder.lower() == new_folder.lower():
            # 폴더 이름은 그대로 두고, 표시 이름(대소문자 등)만 변경하는 경우
            cache["videos"][video_index]["display_title"] = new_display_name
            self._save_cache(cache)
            return True, "표시 이름이 업데이트되었습니다."

        if os.path.exists(new_folder):
            return False, "같은 이름의 프로젝트가 이미 존재합니다."

        # --- 파일 이름 재구성 ---
        # 옛날 프로젝트는 파일명이 audio.mp3, lyrics.lrc 일 수 있음
        old_audio_filename = os.path.basename(old_audio_path) if old_audio_path else "audio.mp3"
        old_lyrics_filename = os.path.basename(old_lyrics_path) if old_lyrics_path else "lyrics.lrc"
        
        # 만약 옛날 프로젝트가 audio/lyrics 파일명을 쓴다면, 폴더 이름 기반으로 된 파일명이 있는지 확인
        safe_old_display_name = self._get_safe_filename(current_display_name)
        expected_old_audio_filename = f"{safe_old_display_name}.mp3"
        if os.path.exists(os.path.join(old_folder, expected_old_audio_filename)):
            old_audio_filename = expected_old_audio_filename

        expected_old_lyrics_filename = f"{safe_old_display_name}.lrc"
        if os.path.exists(os.path.join(old_folder, expected_old_lyrics_filename)):
            old_lyrics_filename = expected_old_lyrics_filename
        # --- 종료 ---

        try:
            # 1. 폴더 이름 변경
            shutil.move(old_folder, new_folder)

            # 2. 파일 이름 변경
            temp_audio_path = os.path.join(new_folder, old_audio_filename)
            temp_lyrics_path = os.path.join(new_folder, old_lyrics_filename)
            
            new_audio_path = os.path.join(new_folder, f"{safe_new_name}.mp3")
            new_lyrics_path = os.path.join(new_folder, f"{safe_new_name}.lrc")

            if os.path.exists(temp_audio_path):
                os.rename(temp_audio_path, new_audio_path)
            if os.path.exists(temp_lyrics_path):
                os.rename(temp_lyrics_path, new_lyrics_path)

            # 3. 캐시 정보 업데이트 (최신 형식으로 업그레이드)
            video_to_update["display_title"] = new_display_name
            video_to_update["project_folder"] = new_folder
            video_to_update["audio_path"] = new_audio_path
            video_to_update["lyrics_path"] = new_lyrics_path
            video_to_update["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if "title" in video_to_update: # 레거시 키 제거
                del video_to_update["title"]
            
            cache["videos"][video_index] = video_to_update
            
            self._save_cache(cache)
            return True, "이름이 성공적으로 변경되었습니다."

        except Exception as e:
            # 롤백 시도
            if os.path.exists(new_folder) and not os.path.exists(old_folder):
                shutil.move(new_folder, old_folder)
            return False, f"이름 변경 중 오류 발생: {e}"

    def rename_project(self, video_id, new_display_name):
        """프로젝트 이름(폴더 및 파일) 및 캐시 정보 변경 (하위 호환성 지원)"""
        cache = self._load_cache()
        video_to_update = None
        video_index = -1

        for i, v in enumerate(cache["videos"]):
            if v["video_id"] == video_id:
                video_to_update = v
                video_index = i
                break
        
        if not video_to_update:
            return False, "비디오를 찾을 수 없습니다."

        # --- 하위 호환성 처리 ---
        old_folder = video_to_update.get("project_folder")
        old_audio_path = video_to_update.get("audio_path")
        old_lyrics_path = video_to_update.get("lyrics_path")
        current_display_name = video_to_update.get("display_title", video_to_update.get("title"))

        if not old_folder:
            if old_audio_path and os.path.exists(old_audio_path):
                old_folder = os.path.dirname(old_audio_path)
            else:
                return False, "오래된 프로젝트 파일 경로를 찾을 수 없어 변경할 수 없습니다."

        if not os.path.isdir(old_folder):
             return False, f"프로젝트 폴더를 찾을 수 없습니다: {old_folder}"
        # --- 종료 ---

        safe_new_name = self._get_safe_filename(new_display_name)
        new_folder = os.path.join(self.downloads_dir, safe_new_name)

        if old_folder.lower() == new_folder.lower():
            # 폴더 이름은 그대로 두고, 표시 이름(대소문자 등)만 변경하는 경우
            cache["videos"][video_index]["display_title"] = new_display_name
            self._save_cache(cache)
            return True, "표시 이름이 업데이트되었습니다."

        if os.path.exists(new_folder):
            return False, "같은 이름의 프로젝트가 이미 존재합니다."

        # --- 파일 이름 재구성 ---
        # 옛날 프로젝트는 파일명이 audio.mp3, lyrics.lrc 일 수 있음
        old_audio_filename = os.path.basename(old_audio_path) if old_audio_path else "audio.mp3"
        old_lyrics_filename = os.path.basename(old_lyrics_path) if old_lyrics_path else "lyrics.lrc"
        
        # 만약 옛날 프로젝트가 audio/lyrics 파일명을 쓴다면, 폴더 이름 기반으로 된 파일명이 있는지 확인
        safe_old_display_name = self._get_safe_filename(current_display_name)
        expected_old_audio_filename = f"{safe_old_display_name}.mp3"
        if os.path.exists(os.path.join(old_folder, expected_old_audio_filename)):
            old_audio_filename = expected_old_audio_filename

        expected_old_lyrics_filename = f"{safe_old_display_name}.lrc"
        if os.path.exists(os.path.join(old_folder, expected_old_lyrics_filename)):
            old_lyrics_filename = expected_old_lyrics_filename
        # --- 종료 ---

        try:
            # 1. 폴더 이름 변경
            shutil.move(old_folder, new_folder)

            # 2. 파일 이름 변경
            temp_audio_path = os.path.join(new_folder, old_audio_filename)
            temp_lyrics_path = os.path.join(new_folder, old_lyrics_filename)
            
            new_audio_path = os.path.join(new_folder, f"{safe_new_name}.mp3")
            new_lyrics_path = os.path.join(new_folder, f"{safe_new_name}.lrc")

            if os.path.exists(temp_audio_path):
                os.rename(temp_audio_path, new_audio_path)
            if os.path.exists(temp_lyrics_path):
                os.rename(temp_lyrics_path, new_lyrics_path)

            # 3. 캐시 정보 업데이트 (최신 형식으로 업그레이드)
            video_to_update["display_title"] = new_display_name
            video_to_update["project_folder"] = new_folder
            video_to_update["audio_path"] = new_audio_path
            video_to_update["lyrics_path"] = new_lyrics_path
            video_to_update["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if "title" in video_to_update: # 레거시 키 제거
                del video_to_update["title"]
            
            cache["videos"][video_index] = video_to_update
            
            self._save_cache(cache)
            return True, "이름이 성공적으로 변경되었습니다."

        except Exception as e:
            # 롤백 시도
            if os.path.exists(new_folder) and not os.path.exists(old_folder):
                shutil.move(new_folder, old_folder)
            return False, f"이름 변경 중 오류 발생: {e}"

    def get_all_cached_videos(self):
        cache = self._load_cache()
        videos = cache.get("videos", [])
        return sorted(videos, key=lambda x: x.get("updated_at", x.get("downloaded_at", "")), reverse=True)
    
    def update_lyrics_file(self, video_id, new_lyrics_content):
        cache = self._load_cache()
        for video in cache["videos"]:
            if video["video_id"] == video_id:
                lyrics_path = video.get("lyrics_path", "")
                if lyrics_path and os.path.exists(os.path.dirname(lyrics_path)):
                    with open(lyrics_path, 'w', encoding='utf-8') as f:
                        f.write(new_lyrics_content)
                    video["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    self._save_cache(cache)
                    return True
        return False
    
    def get_video_by_id(self, video_id):
        """video_id로 비디오 정보 가져오기"""
        cache = self._load_cache()
        for video in cache["videos"]:
            if video["video_id"] == video_id:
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
            
        import shutil
        import os
        
        try:
            audio_path = target_video.get("audio_path", "")
            if audio_path and os.path.exists(audio_path):
                project_dir = os.path.dirname(audio_path)
                if os.path.exists(project_dir):
                    shutil.rmtree(project_dir, ignore_errors=True)
        except Exception as e:
            print(f"[ERROR] 삭제 실패: {e}")
            pass
            
        cache["videos"] = [v for v in cache.get("videos", []) if v.get("video_id") != video_id]
        self._save_cache(cache)
        return True, "삭제 성공"

