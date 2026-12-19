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
    "한글 자막",
    "자막 제공",
    "자막 by",
    "영상편집",
    "영상 편집",
    "다음 영상에서 만나요",
    "다음 주에 또 만나요",
    "다음 시간에 만나요",
)

# 단독 짧은 문장으로 간주/끝부분에 흔히 나오는 환각 문구 (정규화 후 완전 일치 시 제거)
STANDALONE_HALLUCINATIONS = {
    "감사합니다",
    "고맙습니다",
    "수고하셨습니다",
    "수고했습니다",
    "안녕히 계세요",
    "구독",
    "좋아요",
    "번역",
}

# 네이버 스니펫 크롤링 시 제외할 음원 사이트 홍보/잡음 키워드
LYRIC_SNIPPET_BOILERPLATE = (
    "스트리밍 서비스",
    "음원 다운로드",
    "차트를 제공",
    "무단 전재",
    "재배포 금지",
    "저작권",
    "로그인",
    "회원가입",
    "벅스는 대한민국",
    "멜론에서",
    "지니뮤직",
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
                if len(text) > 50 and not any(bp in text for bp in LYRIC_SNIPPET_BOILERPLATE):
                    return text

            # 검색 결과 일반 요약문(.sds-comps-text 등)은 음원 사이트 홍보 문구나 발매일/시간 숫자가 섞여
            # Whisper hotwords 환각을 유발하므로, 공식 가사 카드가 없으면 무리하게 긁지 않고 None 반환
            return None
    except Exception:
        return None


def _normalize_title_for_match(text):
    """곡 제목 비교를 위해 특수문자/공백을 제거한 소문자 문자열을 반환합니다."""
    if not text:
        return ""
    return re.sub(r"[\W_]+", "", text).lower()


def _parse_lrc_lines(lrc_text):
    """[MM:SS.CC] 형식의 LRC 텍스트를 정규화된 줄 리스트로 파싱합니다."""
    lines = []
    if not lrc_text:
        return lines
    for raw in lrc_text.splitlines():
        m = re.match(r"^\s*\[(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?\]\s*(.*)$", raw)
        if not m:
            continue
        mins = int(m.group(1))
        secs = int(m.group(2))
        frac = m.group(3) or "00"
        cs = int(frac[:2].ljust(2, "0"))
        text = m.group(4).strip()
        if not text:
            continue
        lines.append(f"[{mins:02d}:{secs:02d}.{cs:02d}] {text}")
    return lines


def fetch_lrclib_lyrics(query, expected_duration=None):
    """무료 LRCLIB API에서 싱크 가사(길이 일치 시) 또는 원문 가사를 조회합니다."""
    try:
        import httpx
    except ImportError:
        return None, None

    search_keyword = clean_search_query(query)
    if not search_keyword:
        return None, None

    norm_query = _normalize_title_for_match(search_keyword)
    if not norm_query:
        return None, None

    try:
        with httpx.Client(timeout=5.0, headers={"User-Agent": "QuickLRCPro/1.0"}) as client:
            resp = client.get("https://lrclib.net/api/search", params={"q": search_keyword})
            if resp.status_code != 200:
                return None, None
            items = resp.json()
            if not isinstance(items, list) or not items:
                return None, None
    except Exception:
        return None, None

    best_synced = None
    best_plain = None

    for item in items[:8]:
        track_name = item.get("trackName") or ""
        norm_track = _normalize_title_for_match(track_name)
        if not norm_track:
            continue
        # 제목이 서로 포함되거나 상당 부분 일치할 때만 채택
        title_match = (norm_track in norm_query) or (norm_query in norm_track)
        if not title_match:
            continue

        plain = (item.get("plainLyrics") or "").strip()
        if plain and not best_plain:
            best_plain = plain

        synced_raw = (item.get("syncedLyrics") or "").strip()
        item_dur = item.get("duration")
        if synced_raw and expected_duration and item_dur:
            try:
                if abs(float(item_dur) - float(expected_duration)) <= 3.0:
                    parsed = _parse_lrc_lines(synced_raw)
                    if len(parsed) >= 5:
                        best_synced = parsed
                        break
            except (TypeError, ValueError):
                pass

    return best_synced, best_plain


def _parse_vtt_to_lrc(vtt_text):
    """WebVTT 자막 텍스트를 [MM:SS.CC] 형식의 LRC 리스트로 변환합니다."""
    lines = []
    if not vtt_text:
        return lines

    ts_pattern = re.compile(
        r"^(?:(\d{1,2}):)?(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*(?:(\d{1,2}):)?(\d{2}):(\d{2})[.,](\d{3})"
    )
    raw_lines = vtt_text.splitlines()
    i = 0
    prev_text = ""

    while i < len(raw_lines):
        m = ts_pattern.match(raw_lines[i].strip())
        if not m:
            i += 1
            continue

        hours = int(m.group(1) or 0)
        mins = hours * 60 + int(m.group(2))
        secs = int(m.group(3))
        cs = int(m.group(4)[:2])

        i += 1
        cue_parts = []
        while i < len(raw_lines) and raw_lines[i].strip() != "":
            part = re.sub(r"<[^>]+>", "", raw_lines[i]).strip()
            if part:
                cue_parts.append(part)
            i += 1

        text = re.sub(r"\s+", " ", " ".join(cue_parts)).strip()
        # 음악 기호/효과음 표시만 있는 줄 제외
        cleaned_check = re.sub(r"[\[\(\{]?\s*(음악|박수|간주|전주|후주|music|applause|♪|♫|♬|\s)+\s*[\]\)\}]?", "", text, flags=re.IGNORECASE).strip()
        if not cleaned_check or text == prev_text:
            continue

        prev_text = text
        lines.append(f"[{mins:02d}:{secs:02d}.{cs:02d}] {text}")

    return lines


def fetch_youtube_manual_subtitles(subtitles_dict, preferred_lang="ko"):
    """유튜브 업로더가 직접 등록한 수동 자막(CC)이 있으면 VTT를 받아 LRC 리스트로 반환합니다."""
    if not subtitles_dict or not isinstance(subtitles_dict, dict):
        return None
    try:
        import httpx
    except ImportError:
        return None

    # 언어 우선순위 후보 선정 (자동 생성 자막은 제외, 수동 subtitles 딕셔너리만 대상)
    if preferred_lang == "auto":
        lang_candidates = ["ko", "ko-KR", "en", "en-US", "ja", "ja-JP"]
    elif preferred_lang == "ko":
        lang_candidates = ["ko", "ko-KR", "ko-Hang"]
    elif preferred_lang == "en":
        lang_candidates = ["en", "en-US", "en-GB"]
    elif preferred_lang == "ja":
        lang_candidates = ["ja", "ja-JP"]
    else:
        lang_candidates = [preferred_lang]

    selected_tracks = None
    for code in lang_candidates:
        if code in subtitles_dict and subtitles_dict[code]:
            selected_tracks = subtitles_dict[code]
            break
    if not selected_tracks:
        # 접두어 일치 보조 탐색 (예: ko-orig 등)
        if preferred_lang != "auto":
            for k, tracks in subtitles_dict.items():
                if k.lower().startswith(preferred_lang.lower()) and tracks:
                    selected_tracks = tracks
                    break
    if not selected_tracks:
        return None

    vtt_url = None
    for track in selected_tracks:
        if track.get("ext") == "vtt" and track.get("url"):
            vtt_url = track["url"]
            break
    if not vtt_url:
        return None

    try:
        with httpx.Client(timeout=6.0, follow_redirects=True) as client:
            resp = client.get(vtt_url)
            if resp.status_code != 200:
                return None
            parsed = _parse_vtt_to_lrc(resp.text)
            if len(parsed) >= 5:
                return parsed
    except Exception:
        return None
    return None


def build_whisper_hotwords(title, reference_lyrics=None, max_chars=120):
    """Whisper 전 구간(30초 창 전체)의 인식률을 높이기 위한 정제된 hotwords 문자열을 생성합니다."""
    chunks = []
    clean_title = clean_search_query(title or "")
    if clean_title:
        chunks.append(clean_title)

    if reference_lyrics:
        cleaned = re.sub(r"\[[^\]]*\]", " ", reference_lyrics)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if cleaned:
            chunks.append(cleaned)

    combined = " ".join(chunks).strip()
    if not combined:
        return None

    # 숫자 단독 토큰은 제외하고 중복 어절을 줄여 제한 길이 안에 순수 가사 어휘만 담음 (1글자 한국어 단어 보존)
    seen = set()
    unique_tokens = []
    total_len = 0
    for token in combined.split():
        norm = re.sub(r"[^\w가-힣]", "", token)
        if not norm or norm.isdigit() or norm in seen:
            continue
        if total_len + len(norm) + 1 > max_chars:
            break
        seen.add(norm)
        unique_tokens.append(norm)
        total_len += len(norm) + 1

    return " ".join(unique_tokens) if unique_tokens else None


def is_hallucination_segment(text, segment_index, no_speech_prob=0.0, avg_logprob=0.0):
    """Whisper 프롬프트 누출, 자막 크레딧, 간주/아웃트로 환각 문구를 판별합니다."""
    if not text:
        return True

    normalized = re.sub(r"\s+", " ", text).strip()
    stripped_punct = re.sub(r"[\s.!?,~·…\"'()\[\]]+", "", normalized)
    if not stripped_punct:
        return True

    # 1. 전 구간 공통: 대표적인 한국어 Whisper 무음/자막 크레딧 환각 문구 필터링
    if len(normalized) <= 45:
        for phrase in COMMON_WHISPER_HALLUCINATIONS:
            if phrase in normalized:
                return True
        if re.search(r"(한글\s*자막|자막\s*(제공|by)|영상\s*편집|구독과?\s*좋아요)", normalized, flags=re.IGNORECASE):
            return True
        if stripped_punct in STANDALONE_HALLUCINATIONS:
            return True

    # 2. 비음성 확률이 매우 높고 신뢰도도 낮은 간주/페이드아웃 구간 환각(hotwords 메아리 등) 차단
    if no_speech_prob >= 0.85 and avg_logprob < -1.0:
        return True

    # 3. 초반 구간(첫 3개 세그먼트): 프롬프트 누출 방어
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


def _register_nvidia_dll_dirs():
    """venv 내부에 설치된 nvidia CUDA 런타임 DLL 폴더(cublas/cudnn)를 Windows 검색 경로에 등록합니다."""
    if sys.platform != "win32":
        return
    import glob
    import site

    search_roots = []
    try:
        search_roots.extend(site.getsitepackages())
    except Exception:
        pass
    search_roots.append(os.path.join(sys.prefix, "Lib", "site-packages"))

    added = []
    current_path = os.environ.get("PATH", "")
    for root in search_roots:
        nvidia_dir = os.path.join(root, "nvidia")
        if not os.path.isdir(nvidia_dir):
            continue
        for bin_dir in glob.glob(os.path.join(nvidia_dir, "*", "bin")):
            if os.path.isdir(bin_dir) and bin_dir not in added:
                try:
                    os.add_dll_directory(bin_dir)
                except (AttributeError, OSError):
                    pass
                added.append(bin_dir)

    if added:
        os.environ["PATH"] = os.pathsep.join(added) + os.pathsep + current_path


def _can_use_cuda():
    """CUDA GPU 장치와 필수 런타임 DLL(cublas64_12 등)이 실제로 로드 가능한지 사전 검증합니다."""
    _register_nvidia_dll_dirs()
    try:
        import ctranslate2
        if ctranslate2.get_cuda_device_count() <= 0:
            return False
    except Exception:
        return False

    if sys.platform == "win32":
        import ctypes
        for dll_name in ("cublas64_12.dll", "cublasLt64_12.dll"):
            try:
                ctypes.WinDLL(dll_name)
            except OSError:
                return False
    return True


def _is_cuda_runtime_error(exc):
    """전사 도중 발생한 예외가 CUDA/cuBLAS/cuDNN 런타임 오류인지 판별합니다."""
    msg = str(exc).lower()
    keywords = ("cublas", "cudnn", "cuda", "cannot be loaded", "out of memory", "cudnn_ops")
    return any(k in msg for k in keywords)


def load_whisper_model(model_path, force_cpu=False):
    """CUDA GPU 및 런타임 DLL이 준비된 경우 GPU로 로드하고, 아니면 CPU(int8)로 안전하게 폴백합니다."""
    if not force_cpu and _can_use_cuda():
        try:
            print("[STATUS] 🤖 AI 모델 로딩 중... (GPU 가속 활성화)", flush=True)
            return WhisperModel(model_path, device="cuda", compute_type="float16"), "cuda"
        except Exception:
            print("[STATUS] ⚠️ GPU 로딩 실패, CPU 모드로 전환합니다...", flush=True)

    print("[STATUS] 🤖 AI 모델 로딩 중... (CPU 모드)", flush=True)
    return WhisperModel(model_path, device="cpu", compute_type="int8"), "cpu"


def get_video_metadata(youtube_url):
    """유튜브 영상의 ID, 제목, 썸네일 URL, 재생 길이, 수동 자막 목록을 함께 추출합니다."""
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
    }

    try:
        with YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(youtube_url, download=False)
            return {
                "id": info.get("id"),
                "title": info.get("title"),
                "thumbnail": info.get("thumbnail"),
                "duration": info.get("duration"),
                "subtitles": info.get("subtitles") or {},
            }
    except Exception as e:
        print(f"[ERROR] 영상 정보를 가져올 수 없습니다: {e}", flush=True)
        return None


def get_video_info(youtube_url):
    """유튜브 영상의 ID, 제목, 썸네일 URL 추출 (하위 호환용)"""
    meta = get_video_metadata(youtube_url)
    if not meta:
        return None, None, None
    return meta["id"], meta["title"], meta["thumbnail"]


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
        # 1. 비디오 정보 추출 (ID, 원본 제목, 썸네일, 재생 길이, 수동 자막)
        is_local_file = os.path.isfile(target_url)
        video_duration = None
        yt_manual_subtitles = {}
        if is_local_file:
            base_name = os.path.basename(target_url)
            norm_local = os.path.normcase(os.path.normpath(os.path.abspath(target_url)))
            video_id = hashlib.md5(norm_local.encode("utf-8")).hexdigest()[:11]
            original_title = os.path.splitext(base_name)[0]
            thumbnail_url = ""
        else:
            meta = get_video_metadata(target_url)
            if not meta or not meta.get("id") or not meta.get("title"):
                raise Exception("영상 정보를 가져올 수 없습니다")
            video_id = meta["id"]
            original_title = meta["title"]
            thumbnail_url = meta.get("thumbnail") or ""
            video_duration = meta.get("duration")
            yt_manual_subtitles = meta.get("subtitles") or {}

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

            # 3-1. 외부 공식 자막 / 싱크 LRC 우선 탐색 (--force 재추출 시에는 AI 전사 강제)
            lrc_result = None
            lrclib_plain = None

            if not args.force and not is_local_file and yt_manual_subtitles:
                yt_lrc = fetch_youtube_manual_subtitles(yt_manual_subtitles, args.language)
                if yt_lrc:
                    print(f"[STATUS] ✅ 유튜브 공식 자막(CC)을 확보했습니다! ({len(yt_lrc)}줄)", flush=True)
                    print("[PROGRESS] 100", flush=True)
                    lrc_result = yt_lrc

            if lrc_result is None:
                lrclib_synced, lrclib_plain = fetch_lrclib_lyrics(display_title, expected_duration=video_duration)
                if not args.force and lrclib_synced:
                    print(f"[STATUS] ✅ LRCLIB 싱크 가사를 확보했습니다! ({len(lrclib_synced)}줄)", flush=True)
                    print("[PROGRESS] 100", flush=True)
                    lrc_result = lrclib_synced

            # 3-2. 외부 싱크 가사가 없으면 Whisper 노래 최적화 파이프라인 실행
            if lrc_result is None:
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

                model, active_device = load_whisper_model(model_path)

                transcribe_lang = None if args.language == "auto" else args.language
                print(f"[STATUS] 🤖 2/2: AI 가사 추출 시작 ({model_size}, {args.language})... (0%)", flush=True)

                reference_lyrics = lrclib_plain
                if not reference_lyrics and transcribe_lang in ("ko", None):
                    reference_lyrics = fetch_official_lyrics(display_title)

                if reference_lyrics:
                    print(f"[STATUS] 📥 참고 가사 어휘를 확보해 전 구간 인식 보정에 적용합니다. (원문 {len(reference_lyrics)}자)", flush=True)
                else:
                    print("[STATUS] ⚠️ 참고 가사를 찾지 못해 곡 제목과 음원 분석만으로 정밀 추출합니다.", flush=True)

                # hotwords는 condition_on_previous_text=False 상태에서도 곡 전 구간(30초 창 전체)에 적용됨
                hotwords = build_whisper_hotwords(display_title, reference_lyrics, max_chars=120)

                # 노래(찬송가/CCM) 특화 파라미터:
                # - no_speech_threshold=0.90, log_prob_threshold=-1.5: 여린 1절/합창 구간이 비음성으로 증발하는 현상 방지
                # - vad_filter=False: Silero 스피치 VAD가 노래/성가대를 잘라먹는 문제 방지
                transcribe_kwargs = {
                    "beam_size": 5,
                    "word_timestamps": False,
                    "condition_on_previous_text": False,
                    "repetition_penalty": 1.15,
                    "no_speech_threshold": 0.90,
                    "log_prob_threshold": -1.5,
                    "compression_ratio_threshold": 2.4,
                    "vad_filter": False,
                }
                if transcribe_lang is not None:
                    transcribe_kwargs["language"] = transcribe_lang
                if hotwords:
                    transcribe_kwargs["hotwords"] = hotwords

                def run_transcription(active_model):
                    segments_generator, info = active_model.transcribe(audio_path, **transcribe_kwargs)
                    result_lines = []
                    total_duration = info.duration if (info.duration and info.duration > 0) else 1.0

                    for i, segment in enumerate(segments_generator):
                        text = segment.text.strip()
                        no_speech_prob = getattr(segment, "no_speech_prob", 0.0) or 0.0
                        avg_logprob = getattr(segment, "avg_logprob", 0.0) or 0.0
                        if is_hallucination_segment(text, i, no_speech_prob=no_speech_prob, avg_logprob=avg_logprob):
                            print(f"[STATUS] ⚠️ 환각 문구 필터링됨: '{text}'", flush=True)
                            continue

                        percent = min(100, int((segment.end / total_duration) * 100))
                        print(f"[PROGRESS] {percent}", flush=True)

                        total_seconds = max(0.0, segment.start)
                        minutes = int(total_seconds // 60)
                        seconds = int(total_seconds % 60)
                        centiseconds = int((total_seconds * 100) % 100)

                        result_lines.append(f"[{minutes:02d}:{seconds:02d}.{centiseconds:02d}] {text}")
                    return result_lines

                try:
                    lrc_result = run_transcription(model)
                except Exception as transcribe_err:
                    if active_device == "cuda" and _is_cuda_runtime_error(transcribe_err):
                        print("[STATUS] ⚠️ GPU 런타임 오류로 CPU 모드로 자동 전환하여 재시도합니다...", flush=True)
                        model, active_device = load_whisper_model(model_path, force_cpu=True)
                        lrc_result = run_transcription(model)
                    else:
                        raise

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
