import hashlib
import os
import re
import shutil
import sys
import urllib.parse

os.environ["HF_HUB_DISABLE_SYMLINKS"] = "1"
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"

from yt_dlp import YoutubeDL
from faster_whisper import WhisperModel, download_model
from src.utils.cache_manager import CacheManager

# Windows 콘솔에서 이모지(🎵, 🤖) 출력 시 인코딩 오류(cp949) 방지
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


# Whisper 한국어 무음/간주 구간에서 자주 나타나는 대표 환각 문구
COMMON_WHISPER_HALLUCINATIONS = (
    "시청해주셔서 감사합니다",
    "시청해 주셔서 감사합니다",
    "구독과 좋아요",
    "좋아요와 구독",
    "MBC 뉴스",
    "KBS 뉴스",
    "SBS 뉴스",
    "뉴스 이덕영입니다",
    "한글자막",
    "자막 제공",
    "영상편집",
    "다음 영상에서 만나요",
)


def clean_search_query(query):
    """유튜브 제목 특유의 노이즈를 제거하고 아티스트+곡명 위주의 검색어를 생성합니다."""
    if not query:
        return ""

    clean_query = query
    # 1. 괄호 내용 제거
    clean_query = re.sub(r"\(.*?\)", " ", clean_query)
    clean_query = re.sub(r"\[.*?\]", " ", clean_query)
    clean_query = re.sub(r"<.*?>", " ", clean_query)

    # 2. 구분자 단위로 세그먼트 분할
    # 영문 'I', 'l'은 단어 내부 문자를 쪼개지 않도록 앞뒤 공백이 있는 독립 구분자일 때만 분리
    segs = re.split(r"\||/|•|·|:|_|\s+-\s+|\s+[Iㅣl]\s+", clean_query)

    # 3. 유의미한 키워드 필터링
    meaningful_segs = []
    noise_keywords = [
        "한 곡 영상", "예배", "라이브", "live", "mv", "official", "lyrics", "가사",
        "공식", "화질", "4k", "ccm", "찬송가", "worship", "워십", "음원", "단편",
        "full", "hd", "ver", "버전", "곡", "영상", "앨범", "album",
    ]

    for seg in segs:
        seg_clean = seg.strip()
        if not seg_clean:
            continue
        # 날짜(숫자 4~8자리) 제거
        if re.match(r"^\d{4,8}$", seg_clean):
            continue
        # 노이즈 키워드 제거 (영문 키워드는 단어 경계 기준으로 제거해 일반 영단어 손상 방지)
        for kw in noise_keywords:
            if kw.isascii():
                seg_clean = re.sub(rf"\b{re.escape(kw)}\b", "", seg_clean, flags=re.IGNORECASE)
            else:
                seg_clean = re.sub(re.escape(kw), "", seg_clean, flags=re.IGNORECASE)
        seg_clean = re.sub(r"\s+", " ", seg_clean).strip()

        if len(seg_clean) >= 2:
            meaningful_segs.append(seg_clean)

    # 핵심 단어 조합 생성 (보통 곡명 + 아티스트명)
    if len(meaningful_segs) >= 2:
        search_keyword = f"{meaningful_segs[0]} {meaningful_segs[1]}"
    elif len(meaningful_segs) == 1:
        search_keyword = meaningful_segs[0]
    else:
        search_keyword = query.strip()

    # 검색어가 여전히 너무 길면 최대 6개 단어로 제한
    words = search_keyword.split()
    if len(words) > 6:
        search_keyword = " ".join(words[:6])

    return search_keyword.strip()


def fetch_official_lyrics(query):
    """네이버 가사 검색을 통해 공식 가사 또는 핵심 텍스트 스니펫을 크롤링하여 가져옵니다."""
    try:
        import httpx
        from bs4 import BeautifulSoup
    except ImportError:
        return None

    search_keyword = clean_search_query(query)
    if not search_keyword:
        return None

    try:
        encoded_query = urllib.parse.quote(f"{search_keyword} 가사")
        url = f"https://search.naver.com/search.naver?query={encoded_query}"

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            )
        }

        with httpx.Client(headers=headers, timeout=5.0) as client:
            response = client.get(url)
            if response.status_code != 200:
                return None

            soup = BeautifulSoup(response.text, "html.parser")

            # 공식 가사 카드 탐색
            lyric_div = (
                soup.select_one(".intro_box .text_expand")
                or soup.select_one(".lyric_area .text_expand")
                or soup.select_one("._lyric_text")
                or soup.select_one(".lyric_box .text_expand")
                or soup.select_one(".api_txt_lines.lyric_area")
                or soup.select_one(".lyric_txt")
            )

            if lyric_div:
                for br in lyric_div.find_all("br"):
                    br.replace_with(" ")
                text = re.sub(r"\s+", " ", lyric_div.get_text()).strip()
                if len(text) > 50:
                    return text

            # 공식 가사 카드가 없는 경우 검색 결과 요약문에서 힌트 어휘 수집
            snippets = []
            desc_tags = (
                soup.select(".sds-comps-text")
                or soup.select(".api_txt_lines")
                or soup.select(".total_dsc")
                or soup.select(".desc")
            )
            hint_keywords = (
                "가사", "작사", "작곡", "노래", "곡", "lyrics",
                "찬양", "주님", "예수", "은혜", "사랑", "마음", "성령", "예배", "ccm",
            )
            for tag in desc_tags:
                txt = tag.get_text().strip()
                txt_lower = txt.lower()
                if len(txt) > 20 and any(k in txt_lower for k in hint_keywords):
                    snippets.append(re.sub(r"\s+", " ", txt))

            if snippets:
                combined_snippets = " ".join(snippets[:10])
                unique_words = []
                seen = set()
                for w in combined_snippets.split():
                    w_clean = re.sub(r"[^\w]", "", w)
                    if len(w_clean) >= 2 and w_clean not in seen:
                        seen.add(w_clean)
                        unique_words.append(w_clean)
                return " ".join(unique_words)

            return None
    except Exception:
        return None


def is_hallucination_segment(text, segment_index):
    """Whisper 프롬프트 누출 및 간주 구간 대표 환각 문구를 판별합니다."""
    if not text:
        return True

    normalized = re.sub(r"\s+", " ", text).strip()

    # 1. 전 구간 공통: 대표적인 한국어 Whisper 무음 환각 문구 필터링
    if len(normalized) <= 40:
        for phrase in COMMON_WHISPER_HALLUCINATIONS:
            if phrase in normalized:
                return True

    # 2. 초반 구간(첫 3개 세그먼트): initial_prompt가 그대로 흘러나온 경우 필터링
    if segment_index < 3:
        strong_prompt_phrases = (
            "정밀 전사",
            "소리 나는 대로",
            "앞뒤 흐름",
            "한글 맞춤법",
            "올바른 띄어쓰기",
            "조사를 엄격히",
            "음악 소리나 간주",
            "가사를 지어내지",
            "참고 가사 원문",
            "정밀한 타임스탬프",
            "유지하세요",
            "유지하십시오",
        )
        if any(p in normalized for p in strong_prompt_phrases):
            return True

        prompt_keywords = (
            "한국어 노래 가사",
            "찬송가",
            "CCM",
            "전사입니다",
            "맞춤법",
            "띄어쓰기",
            "타임스탬프",
            "지어내지",
            "가사입니다",
        )
        match_count = sum(1 for kw in prompt_keywords if kw in normalized)
        if match_count >= 2:
            return True

    return False


def load_whisper_model(model_path):
    """CUDA GPU가 사용 가능하면 GPU로 로드하고, 아니면 CPU(int8)로 안전하게 폴백합니다."""
    use_cuda = False
    try:
        import ctranslate2
        use_cuda = ctranslate2.get_cuda_device_count() > 0
    except Exception:
        use_cuda = False

    if use_cuda:
        try:
            print("[STATUS] 🤖 AI 모델 로딩 중... (GPU 가속 활성화)", flush=True)
            return WhisperModel(model_path, device="cuda", compute_type="float16")
        except Exception:
            print("[STATUS] ⚠️ GPU 로딩 실패, CPU 모드로 전환합니다...", flush=True)

    return WhisperModel(model_path, device="cpu", compute_type="int8")


def get_video_info(youtube_url):
    """유튜브 영상의 ID, 제목, 썸네일 URL 추출"""
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
    }

    try:
        with YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(youtube_url, download=False)
            return info.get("id"), info.get("title"), info.get("thumbnail")
    except Exception as e:
        print(f"[ERROR] 영상 정보를 가져올 수 없습니다: {e}", flush=True)
        return None, None, None


def download_audio(youtube_url, output_path):
    """유튜브에서 오디오 다운로드"""
    print("[STATUS] 🎵 1/2: 유튜브에서 오디오를 다운로드하는 중...", flush=True)

    ydl_opts = {
        "format": "bestaudio/best",
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }],
        "postprocessor_args": {
            "ffmpeg": ["-hide_banner", "-loglevel", "panic"]
        },
        "outtmpl": output_path,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
    }

    with YoutubeDL(ydl_opts) as ydl:
        ydl.download([youtube_url])

    return f"{output_path}.mp3"


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="유튜브 오디오 및 가사 추출기")
    parser.add_argument("url", help="유튜브 영상 URL 또는 로컬 오디오 경로")
    parser.add_argument("--title", help="저장할 때 사용할 제목 (선택 사항)")
    parser.add_argument("--thumbnail-url", help="썸네일 URL (내부 사용)")
    parser.add_argument("--info-only", action="store_true", help="오디오/가사 다운로드 없이 정보만 가져옴")
    parser.add_argument("--force", action="store_true", help="기존 파일 캐시를 무시하고 강제로 다시 추출합니다.")
    parser.add_argument("--custom-id", help="중복 세션을 방지하기 위한 강제 커스텀 비디오 ID")
    parser.add_argument("--model", default="large-v3", choices=["large-v3", "medium", "small"], help="Whisper AI 모델 크기")
    parser.add_argument("--language", default="ko", choices=["ko", "en", "ja", "auto"], help="전사 언어 (auto는 자동 감지)")

    args = parser.parse_args()
    target_url = args.url
    display_title = args.title
    created_temp_audio_path = None

    try:
        # 1. 비디오 정보 추출 (ID, 원본 제목, 썸네일)
        is_local_file = os.path.isfile(target_url)
        if is_local_file:
            base_name = os.path.basename(target_url)
            norm_local = os.path.normcase(os.path.normpath(os.path.abspath(target_url)))
            video_id = hashlib.md5(norm_local.encode("utf-8")).hexdigest()[:11]
            original_title = os.path.splitext(base_name)[0]
            thumbnail_url = ""
        else:
            video_id, original_title, thumbnail_url = get_video_info(target_url)
            if not video_id or not original_title:
                raise Exception("영상 정보를 가져올 수 없습니다")

        # '새 프로젝트로 만들기' 선택 시 넘겨준 고유 ID로 강제 교체
        if args.custom_id:
            video_id = args.custom_id

        final_thumbnail_url = args.thumbnail_url if args.thumbnail_url else thumbnail_url

        if args.info_only:
            print(f"[VIDEO_ID] {video_id}", flush=True)
            print(f"[TITLE] {original_title}", flush=True)
            print(f"[THUMBNAIL_URL] {final_thumbnail_url}", flush=True)
            sys.exit(0)

        if not display_title:
            display_title = original_title

        project_root = os.path.dirname(os.path.abspath(__file__))
        cache_manager = CacheManager(project_root)

        # 2. 캐시 확인
        cached_video = cache_manager.get_video_by_id(video_id)
        if (
            not args.force
            and cached_video
            and os.path.exists(cached_video.get("audio_path", ""))
            and os.path.exists(cached_video.get("lyrics_path", ""))
        ):
            print("[STATUS] ✅ 캐시에서 찾았습니다. 다시 사용합니다!", flush=True)
            audio_path = cached_video["audio_path"]
            lyrics_path = cached_video["lyrics_path"]
        else:
            # 3. 캐시가 없거나 강제 재추출이면 다운로드 및 전사
            print("[STATUS] 📥 새 프로젝트를 준비합니다...", flush=True)

            temp_audio_dir = os.path.join(project_root, "temp_audio")
            os.makedirs(temp_audio_dir, exist_ok=True)
            temp_audio_path_base = os.path.join(temp_audio_dir, video_id)

            if args.force and cached_video and os.path.exists(cached_video.get("audio_path", "")):
                print("[STATUS] 🎵 기존 음원 파일을 사용하여 가사 추출만 재진행합니다.", flush=True)
                audio_path = cached_video["audio_path"]
            elif is_local_file:
                ext = os.path.splitext(target_url)[1].lower() or ".mp3"
                audio_path = temp_audio_path_base + ext
                if os.path.normcase(os.path.abspath(target_url)) != os.path.normcase(os.path.abspath(audio_path)):
                    shutil.copy2(target_url, audio_path)
                    created_temp_audio_path = audio_path
            else:
                audio_path = download_audio(target_url, temp_audio_path_base)
                created_temp_audio_path = audio_path

            # 가사 추출 모델 로드
            model_size = args.model or "large-v3"
            try:
                model_path = download_model(model_size, local_files_only=True)
                print(f"[STATUS] 🤖 AI 모델({model_size}) 로딩 중...", flush=True)
            except Exception:
                print(
                    f"[STATUS] 🤖 AI 모델({model_size}) 최초 다운로드 중... "
                    "(용량에 따라 수 분 소요될 수 있습니다. 창을 끄지 마세요!)",
                    flush=True,
                )
                model_path = download_model(model_size)
                print(f"[STATUS] 🤖 AI 모델({model_size}) 다운로드 완료 및 로딩 중...", flush=True)

            model = load_whisper_model(model_path)

            transcribe_lang = None if args.language == "auto" else args.language
            print(f"[STATUS] 🤖 2/2: AI 가사 추출 시작 ({model_size}, {args.language})... (0%)", flush=True)

            prompt = None
            if transcribe_lang == "ko":
                prompt = (
                    "한국어 노래 가사(찬송가/CCM) 정밀 전사입니다. "
                    "소리 나는 대로 적지 말고, 문장의 앞뒤 흐름을 파악하여 정확한 한글 맞춤법, "
                    "올바른 띄어쓰기, 조사를 엄격히 적용하십시오. 음악 소리나 간주에는 가사를 지어내지 마세요."
                )
                official_lyrics = fetch_official_lyrics(display_title)
                if official_lyrics:
                    print(f"[STATUS] 📥 공식 가사 원문을 인터넷에서 참고용으로 확보했습니다! (길이: {len(official_lyrics)}자)", flush=True)
                    prompt += f"\n\n[참고 가사 원문]\n{official_lyrics[:600]}"
                else:
                    print("[STATUS] ⚠️ 인터넷에서 공식 가사 원문을 찾지 못했습니다. 소리 분석만으로 정밀 추출을 진행합니다.", flush=True)
            elif transcribe_lang == "en":
                prompt = "Accurate song lyrics transcription. Do not hallucinate lyrics during instrumental sections."
            elif transcribe_lang == "ja":
                prompt = "正確な歌詞の文字起こしです。間奏や音楽のみの区間では歌詞を生成しないでください。"

            # segment.start만 사용하므로 불필요한 word_timestamps 연산은 비활성화하여 속도 향상
            transcribe_kwargs = {
                "beam_size": 8 if model_size == "large-v3" else 5,
                "word_timestamps": False,
                "condition_on_previous_text": False,
                "repetition_penalty": 1.15,
                "no_speech_threshold": 0.6,
                "compression_ratio_threshold": 2.4,
            }
            if transcribe_lang is not None:
                transcribe_kwargs["language"] = transcribe_lang
            if prompt:
                transcribe_kwargs["initial_prompt"] = prompt

            segments_generator, info = model.transcribe(audio_path, **transcribe_kwargs)

            lrc_result = []
            total_duration = info.duration if (info.duration and info.duration > 0) else 1.0

            for i, segment in enumerate(segments_generator):
                text = segment.text.strip()
                if is_hallucination_segment(text, i):
                    print(f"[STATUS] ⚠️ 환각 문구 필터링됨: '{text}'", flush=True)
                    continue

                percent = min(100, int((segment.end / total_duration) * 100))
                print(f"[PROGRESS] {percent}", flush=True)

                total_seconds = max(0.0, segment.start)
                minutes = int(total_seconds // 60)
                seconds = int(total_seconds % 60)
                centiseconds = int((total_seconds * 100) % 100)

                lrc_result.append(f"[{minutes:02d}:{seconds:02d}.{centiseconds:02d}] {text}")

            # 4. 캐시에 추가 및 가사 파일 기록
            new_entry = cache_manager.add_video_to_cache(
                video_id=video_id,
                url=target_url,
                original_title=original_title,
                display_title=display_title,
                temp_audio_path=audio_path,
                thumbnail_url=final_thumbnail_url,
            )

            audio_path = new_entry["audio_path"]
            lyrics_path = new_entry["lyrics_path"]

            with open(lyrics_path, "w", encoding="utf-8") as f:
                f.write("\n".join(lrc_result))

        # 5. 최종 결과 출력
        print(f"[VIDEO_ID] {video_id}", flush=True)
        print(f"[TITLE] {display_title}", flush=True)
        print(f"[AUDIO_PATH] {audio_path}", flush=True)
        print(f"[LYRICS_PATH] {lyrics_path}", flush=True)
        print("[STATUS] ✅ 추출 완료! 에디터에 가사를 불러옵니다.", flush=True)

    except Exception as e:
        print(f"[ERROR] {e}", flush=True)
        sys.exit(1)
    finally:
        # 생성한 임시 오디오 파일은 성공/실패 여부와 무관하게 정리
        if created_temp_audio_path and os.path.exists(created_temp_audio_path):
            try:
                os.remove(created_temp_audio_path)
            except OSError:
                pass
