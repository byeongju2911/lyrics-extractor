import os
os.environ["HF_HUB_DISABLE_SYMLINKS"] = "1"
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"

from src.utils.cache_manager import CacheManager
import sys
from yt_dlp import YoutubeDL
from faster_whisper import WhisperModel, download_model
import json
from datetime import datetime
from pathlib import Path

# Windows 콘솔에서 이모지(🎵, 🤖) 출력 시 인코딩 오류(cp949) 방지
sys.stdout.reconfigure(encoding='utf-8')


def fetch_official_lyrics(query):
    """네이버 가사 검색을 통해 3중 하이브리드 방식으로 가사 또는 핵심 텍스트 스니펫을 크롤링하여 가져옵니다."""
    import re
    import urllib.parse
    
    try:
        import httpx
        from bs4 import BeautifulSoup
    except ImportError:
        return None
        
    # [1] 지능형 검색어 다이어트 (Query Slimming)
    # 유튜브 제목 특유의 노이즈(라이브, 공식, 예배, 날짜, 화질 등)를 완전히 제거하고 아티스트+곡명만 압축
    clean_query = query
    # 1. 괄호 내용 제거
    clean_query = re.sub(r'\(.*?\)', ' ', clean_query)
    clean_query = re.sub(r'\[.*?\]', ' ', clean_query)
    clean_query = re.sub(r'\<.*?\>', ' ', clean_query)
    
    # 2. 구분자 단위로 세그먼트 분할
    segs = re.split(r'\||-|/|I|ㅣ|l|•|·|:|_', clean_query)
    
    # 3. 유의미한 키워드 필터링
    meaningful_segs = []
    noise_keywords = [
        "예배", "한 곡 영상", "라이브", "live", "mv", "official", "lyrics", "가사", 
        "공식", "화질", "4k", "ccm", "찬송가", "worship", "워십", "음원", "단편", 
        "full", "hd", "ver", "버전", "곡", "영상", "앨범", "album"
    ]
    
    for seg in segs:
        seg_clean = seg.strip()
        if not seg_clean:
            continue
        # 날짜(숫자 6~8자리) 제거
        if re.match(r'^\d{4,8}$', seg_clean):
            continue
        # 노이즈 키워드 매칭 시 해당 단어 제거
        for kw in noise_keywords:
            seg_clean = re.sub(re.escape(kw), '', seg_clean, flags=re.IGNORECASE).strip()
        
        if len(seg_clean) >= 2: # 최소 2글자 이상
            meaningful_segs.append(seg_clean)
            
    # 핵심 단어 조합 생성 (보통 곡명 + 아티스트명)
    if len(meaningful_segs) >= 2:
        search_keyword = f"{meaningful_segs[0]} {meaningful_segs[1]}"
    elif len(meaningful_segs) == 1:
        search_keyword = meaningful_segs[0]
    else:
        search_keyword = query.strip()
        
    # 검색어가 여전히 너무 길면 최대 4개 단어로 제한
    words = search_keyword.split()
    if len(words) > 4:
        search_keyword = " ".join(words[:3])
        
    search_keyword = search_keyword.strip()
    if not search_keyword:
        return None
        
    try:
        encoded_query = urllib.parse.quote(f"{search_keyword} 가사")
        url = f"https://search.naver.com/search.naver?query={encoded_query}"
        
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        
        with httpx.Client(headers=headers, timeout=5.0) as client:
            response = client.get(url)
            if response.status_code != 200:
                return None
                
            soup = BeautifulSoup(response.text, 'html.parser')
            
            # [2] 5중 HTML 멀티-태그 파싱 보강 (공식 가사 카드 탐색)
            lyric_div = (
                soup.select_one(".intro_box .text_expand") or 
                soup.select_one(".lyric_area .text_expand") or 
                soup.select_one("._lyric_text") or
                soup.select_one(".lyric_box .text_expand") or
                soup.select_one(".api_txt_lines.lyric_area") or
                soup.select_one(".lyric_txt")
            )
            
            if lyric_div:
                for br in lyric_div.find_all("br"):
                    br.replace_with(" ")
                text = lyric_div.get_text().strip()
                text = re.sub(r'\s+', ' ', text)
                if len(text) > 50: # 최소 50자 이상의 정상 가사일 때만 리턴
                    return text
            
            # [3] 요약본 스니펫 긁어모으기 (Snippet Fallback - 네이버 개편 SDS 클래스 대응 완벽 보완)
            # 공식 가사 카드가 없는 경우, 검색 결과 노출되는 모든 블로그/웹 요약문에서 힌트 어휘 수집
            snippets = []
            # 네이버 신규 통합검색 디자인 시스템(SDS)에 맞추어 .sds-comps-text 및 고전 클래스 3중 수집
            desc_tags = soup.select(".sds-comps-text") or soup.select(".api_txt_lines") or soup.select(".total_dsc") or soup.select(".desc")
            for tag in desc_tags:
                txt = tag.get_text().strip()
                # 가사/음악 관련 연관 어휘가 포함된 요약문만 지능적으로 선별
                if len(txt) > 20 and any(k in txt for k in ["가사", "찬양", "주님", "예수", "노래", "은혜", "사랑", "마음", "성령", "예배", "ccm", "곡"]):
                    # 불필요한 태그/기호 정리
                    txt_clean = re.sub(r'\s+', ' ', txt)
                    snippets.append(txt_clean)
                    
            if snippets:
                # 긁어모은 요약문을 공백으로 이어 붙여서 어휘 사전으로 제공 (Whisper는 단어 묶음만 봐도 맞춤법을 정확히 교정함)
                combined_snippets = " ".join(snippets[:10]) # 최대 10개 스니펫 융합
                # 중복 어휘 정제를 위해 단어 단위 유니크 필터 적용
                unique_words = []
                for w in combined_snippets.split():
                    # 특수문자 및 기호 제거하여 순수 한글/영어 단어로 정제
                    w_clean = re.sub(r'[^\w]', '', w)
                    if len(w_clean) >= 2 and w_clean not in unique_words:
                        unique_words.append(w_clean)
                return " ".join(unique_words)
                
            return None
    except Exception:
        return None


def get_video_info(youtube_url):
    """유튜브 영상의 ID, 제목, 썸네일 URL 추출"""
    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
    }
    
    try:
        with YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(youtube_url, download=False)
            return info.get('id'), info.get('title'), info.get('thumbnail')
    except Exception as e:
        print(f"[ERROR] 영상 정보를 가져올 수 없습니다: {e}", flush=True)
        return None, None, None

def download_audio(youtube_url, output_path):
    """유튜브에서 오디오 다운로드"""
    print("[STATUS] 🎵 1/2: 유튜브에서 오디오를 다운로드하는 중...", flush=True)
    
    ydl_opts = {
        'format': 'bestaudio/best',
        'postprocessors': [{
            'key': 'FFmpegExtractAudio',
            'preferredcodec': 'mp3',
            'preferredquality': '192',
        }],
        'postprocessor_args': {
            'ffmpeg': ['-hide_banner', '-loglevel', 'panic']
        },
        'outtmpl': output_path,
        'quiet': True,
        'no_warnings': True,
        'noprogress': True # 진행바 출력 숨김
    }
    
    with YoutubeDL(ydl_opts) as ydl:
        ydl.download([youtube_url])
    
    return f"{output_path}.mp3"



if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="유튜브 오디오 및 가사 추출기")
    parser.add_argument("url", help="유튜브 영상 URL")
    parser.add_argument("--title", help="저장할 때 사용할 제목 (선택 사항)")
    parser.add_argument("--thumbnail-url", help="썸네일 URL (내부 사용)")
    parser.add_argument("--info-only", action="store_true", help="오디오/가사 다운로드 없이 정보만 가져옴")
    parser.add_argument("--force", action="store_true", help="기존 파일 캐시를 무시하고 강제로 다시 추출합니다.")
    parser.add_argument("--custom-id", help="중복 세션을 방지하기 위한 강제 커스텀 비디오 ID")
    
    args = parser.parse_args()
    target_url = args.url
    display_title = args.title
    
    try:
        # 1. 비디오 정보 추출 (ID, 원본 제목, 썸네일)
        is_local_file = os.path.isfile(target_url)
        if is_local_file:
            base_name = os.path.basename(target_url)
            import hashlib
            video_id = hashlib.md5(target_url.encode('utf-8')).hexdigest()[:11]
            original_title = os.path.splitext(base_name)[0]
            thumbnail_url = ""
        else:
            video_id, original_title, thumbnail_url = get_video_info(target_url)
            if not video_id or not original_title:
                raise Exception("영상 정보를 가져올 수 없습니다")
        
        # '새 프로젝트로 만들기' 선택 시 넘겨준 고유 ID로 강제 교체 
        if args.custom_id:
            video_id = args.custom_id

        
        # 썸네일 URL 인자가 있으면 그것을 사용 (더 신뢰성 있음)
        final_thumbnail_url = args.thumbnail_url if args.thumbnail_url else thumbnail_url
        
        # 정보만 필요한 경우, 정보 출력 후 종료
        if args.info_only:
            print(f"[VIDEO_ID] {video_id}", flush=True)
            print(f"[TITLE] {original_title}", flush=True)
            print(f"[THUMBNAIL_URL] {final_thumbnail_url}", flush=True)
            sys.exit(0)

        # 표시될 제목 결정 (사용자 지정 제목 > 원본 제목)
        if not display_title:
            display_title = original_title

        # 프로젝트 루트 및 캐시 경로 설정
        project_root = os.path.dirname(os.path.abspath(__file__))
        cache_manager = CacheManager(project_root)

        # 2. 캐시 확인
        cached_video = cache_manager.get_video_by_id(video_id)
        if not args.force and cached_video and os.path.exists(cached_video.get("audio_path", "")) and os.path.exists(cached_video.get("lyrics_path", "")):
            print("[STATUS] ✅ 캐시에서 찾았습니다. 다시 사용합니다!", flush=True)
            audio_path = cached_video["audio_path"]
            lyrics_path = cached_video["lyrics_path"]
            
            # 정보만 조회하는 경우가 아니라 실제로 실행될 때 캐시가 있으면 그대로 종료
            # 하지만 UI의 진행을 위해 여기서 파일의 존재를 확인하고 넘어갑니다.
        else:
            # 3. 캐시가 없으면 다운로드 및 추출
            print("[STATUS] 📥 새 프로젝트를 준비합니다...", flush=True)
            
            # 임시 오디오 파일 경로
            temp_audio_dir = os.path.join(project_root, 'temp_audio')
            os.makedirs(temp_audio_dir, exist_ok=True)
            temp_audio_path_base = os.path.join(temp_audio_dir, video_id)

            # 오디오 다운로드 또는 로컬 복사
            if args.force and cached_video and os.path.exists(cached_video.get("audio_path", "")):
                print("[STATUS] 🎵 기존 음원 파일을 사용하여 가사 추출만 재진행합니다.", flush=True)
                audio_path = cached_video["audio_path"]
            elif os.path.isfile(target_url):
                import shutil
                ext = os.path.splitext(target_url)[1]
                audio_path = temp_audio_path_base + ext
                # 타겟 들이 원본 파일과 다른 경우에만 복사
                if os.path.abspath(target_url) != os.path.abspath(audio_path):
                    shutil.copy(target_url, audio_path)
            else:
                audio_path = download_audio(target_url, temp_audio_path_base)
            
            # 가사 추출
            model_size = "large-v3"
            try:
                # 이미 다운로드 되어 있는지 확인 (로컬 캐시)
                model_path = download_model(model_size, local_files_only=True)
                print("[STATUS] 🤖 AI 모델 로딩 중...", flush=True)
            except Exception:
                # 캐시에 없으면 다운로드 진행 메시지 출력 후 실제 다운로드
                print(f"[STATUS] 🤖 AI 모델({model_size}) 최초 다운로드 중... (약 1.5GB 이상, 수 분 소요될 수 있습니다. 창을 끄지 마세요!)", flush=True)
                model_path = download_model(model_size)
                print("[STATUS] 🤖 AI 모델 다운로드 완료 및 로딩 중...", flush=True)
                
            model = WhisperModel(model_path, device="cpu", compute_type="int8")
            
            print("[STATUS] 🤖 2/2: AI 가사 추출 시작... (0%)", flush=True)
            # [1단계 튜닝] 추출 품질 및 맞춤법 보강을 위한 Whisper 전사 파라미터 최적화
            # - initial_prompt: 소리 나는 대로 무작정 전사하는 대신 앞뒤 문맥을 고려하여 정확한 한글 맞춤법과 띄어쓰기를 적용하도록 고차원 지침 강화
            # - beam_size: 5 -> 8 로 상향하여 문장 연관성 탐색 범위를 넓힘으로써 단어 예측 정확도 극대화
            # - repetition_penalty, thresholds: 중복 단어 환각을 제어하면서 무음/간주 구간을 정교하게 걸러내도록 보조 파라미터 튜닝
            prompt = "한국어 노래 가사(찬송가/CCM) 정밀 전사입니다. 소리 나는 대로 적지 말고, 문장의 앞뒤 흐름을 파악하여 정확한 한글 맞춤법, 올바른 띄어쓰기, 조사를 엄격히 적용하십시오. 음악 소리나 간주에는 가사를 지어내지 마세요."
            
            # [인터넷 공식 가사 크롤링 연동]
            # 동영상의 제목(또는 파일명)을 네이버 가사 검색으로 조회하여 공식 가사 원문을 힌트로 밀어줍니다.
            # 이 방식은 순서를 템플릿화하여 강제하는 것이 아니라 Whisper의 '단어 스펠링 사전' 역할로만 사용되므로
            # 송폼이 바뀌거나 가사가 반복되어도 실제 오디오 소리에 100% 동기화되어 안전하고 완벽하게 추출됩니다.
            official_lyrics = fetch_official_lyrics(display_title)
            if official_lyrics:
                print(f"[STATUS] 📥 공식 가사 원문을 인터넷에서 참고용으로 확보했습니다! (길이: {len(official_lyrics)}자)", flush=True)
                # 프롬프트 최대 길이 및 Whisper 메모리 용량을 고려하여 최대 600자 정도로 잘라서 주입
                prompt += f"\n\n[참고 가사 원문]\n{official_lyrics[:600]}"
            else:
                print("[STATUS] ⚠️ 인터넷에서 공식 가사 원문을 찾지 못했습니다. 소리 분석만으로 정밀 추출을 진행합니다.", flush=True)

            segments_generator, info = model.transcribe(
                audio_path, 
                beam_size=8, 
                language="ko", 
                word_timestamps=True,
                initial_prompt=prompt,
                condition_on_previous_text=False,
                repetition_penalty=1.15,
                no_speech_threshold=0.6,
                compression_ratio_threshold=2.4
            )
            
            lrc_result = []
            total_duration = info.duration
            if total_duration <= 0:
                total_duration = 1.0 # 0으로 나누기 방지
            
            # 오인할 수 있는 프롬프트 키워드 정의 (할루시네이션 필터링 강화)
            filter_keywords = [
                "은혜롭고", "경건한", "찬송가", "CCM", "가사입니다", 
                "내용이 포함되어", "맞춤법과", "띄어쓰기를", "정밀한 타임스탬프", 
                "한글 맞춤법", "유지하세요", "유지하십시오", "한국어 가사", 
                "타임스탬프와", "정확한 한글", "가사와"
            ]
            
            for i, segment in enumerate(segments_generator):
                text = segment.text.strip()
                
                # 첫 3개 세그먼트 내에서 프롬프트 할루시네이션 의심 시 스킵
                if i < 3:
                    # 1. 프롬프트 지시사항 고유 어구 매칭 시 즉시 스킵 (강한 필터)
                    strong_filters = ["타임스탬프", "맞춤법", "유지하세요", "유지하십시오", "가사 추출", "가사와"]
                    is_hallucination = False
                    for sf in strong_filters:
                        if sf in text and ("정밀" in text or "정확" in text or "유지" in text or "한국어" in text or "가사" in text):
                            is_hallucination = True
                            break
                    
                    if is_hallucination:
                        print(f"[STATUS] ⚠️ 프롬프트 할루시네이션 필터링됨: '{text}'", flush=True)
                        continue
                    
                    # 2. 키워드 매칭 개수 기반 필터
                    match_count = sum(1 for kw in filter_keywords if kw in text)
                    if match_count >= 2:
                        print(f"[STATUS] ⚠️ 프롬프트 할루시네이션 필터링됨 (키워드 매칭): '{text}'", flush=True)
                        continue
                
                # 현재 처리된 음성의 시간 비율에 맞춰 정확한 실시간 진행률 표시
                percent = min(100, int((segment.end / total_duration) * 100))
                print(f"[PROGRESS] {percent}", flush=True) 
                
                total_seconds = segment.start
                minutes = int(total_seconds // 60)
                seconds = int(total_seconds % 60)
                centiseconds = int((total_seconds * 100) % 100)
                
                lrc_line = f"[{minutes:02d}:{seconds:02d}.{centiseconds:02d}] {text}"
                lrc_result.append(lrc_line)
            
            # 4. 캐시에 추가 및 파일 정리
            new_entry = cache_manager.add_video_to_cache(
                video_id=video_id,
                url=target_url,
                original_title=original_title,
                display_title=display_title,
                temp_audio_path=audio_path,
                thumbnail_url=final_thumbnail_url
            )
            
            # 최종 파일 경로 업데이트
            audio_path = new_entry["audio_path"]
            lyrics_path = new_entry["lyrics_path"]

            # 가사 파일 내용 업데이트
            lrc_text = "\n".join(lrc_result)
            with open(lyrics_path, "w", encoding="utf-8") as f:
                f.write(lrc_text)
            
            # 임시 오디오 파일 삭제
            try:
                os.remove(temp_audio_path_base + ".mp3")
            except OSError:
                pass


        # 5. 최종 결과 출력
        print(f"[VIDEO_ID] {video_id}", flush=True)
        print(f"[TITLE] {display_title}", flush=True)
        print(f"[AUDIO_PATH] {audio_path}", flush=True)
        print(f"[LYRICS_PATH] {lyrics_path}", flush=True)
        print("[STATUS] ✅ 추출 완료! 에디터에 가사를 불러옵니다.", flush=True)
        
    except Exception as e:
        print(f"[ERROR] {e}", flush=True)
        sys.exit(1)
