# QuickLRC Pro - 가사 에디터

유튜브 영상 또는 로컬 오디오 파일에서 AI(Whisper)로 가사와 타임스탬프를 자동 추출하고 편집할 수 있는 LRC 가사 에디터입니다.

## 🚀 빠른 시작

### 1. 사전 준비
- **Python 3.12+**
- **FFmpeg** (유튜브 오디오 MP3 변환 시 필요, 시스템 PATH 등록)

### 2. 가상환경 및 의존성 설치
```powershell
cd "d:\_projects\05. 가사추출기"
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. 프로그램 실행

**방법 1: 배치 파일 더블클릭**
- `run.bat` 파일을 더블클릭하면 콘솔 창 없이 바로 실행됩니다.

**방법 2: PowerShell 스크립트**
```powershell
.\run.ps1
```

**방법 3: 직접 실행**
```powershell
.\venv\Scripts\Activate.ps1
python main.py
```

---

## 📁 프로젝트 구조

```text
05. 가사추출기/
├── main.py                      # 메인 애플리케이션 진입점
├── extractor.py                 # 유튜브/로컬 오디오 및 AI(Whisper) 가사 추출 엔진
├── src/
│   ├── ui/
│   │   ├── main_window.py       # 메인 에디터 윈도우 (UI, 플레이어, 검색, 자동저장)
│   │   └── widgets.py           # 커스텀 위젯 (가사 행, 슬라이더, 진행창, 미리보기 등)
│   ├── logic/
│   │   └── threads.py           # 백그라운드 가사 추출 스레드 (서브프로세스 제어)
│   └── utils/
│       └── cache_manager.py     # 프로젝트 캐시(cache.json) 및 다운로드 폴더 관리
├── requirements.txt             # Python 의존성 목록
├── run.bat                      # Windows 실행 배치 파일
├── run.ps1                      # PowerShell 실행 스크립트
├── RELEASE_NOTES.md             # 패치 노트
└── downloads/                   # 추출된 프로젝트 저장 폴더 (자동 생성)
```

---

## ✨ 주요 기능

- 🎵 **유튜브 URL 및 로컬 오디오 자동 가사 추출** (`yt-dlp` + `faster-whisper`, CUDA GPU 자동 감지 및 CPU 폴백)
- 🔍 **네이버 가사 검색 연동 힌트 주입** (전사 맞춤법 보강)
- ✏️ **가사 및 타임스탬프 실시간 편집** (자동 포맷 보정, 시간순 자동 정렬, 재생 시각 즉시 동기화 `⏱️`)
- ⏯️ **내장 오디오 플레이어** (클릭/드래그 탐색, 배속 조절, 볼륨 조절, 키보드 단축키)
- 🎯 **실시간 가사 하이라이트 및 자동 스크롤**
- 💾 **자동 저장 및 미리보기/내보내기** (`.lrc` 파일 저장 및 클립보드 복사)
- 📂 **프로젝트 캐시 관리** (검색, 이름 변경, 삭제, 드래그 앤 드롭 지원)

---

## 🛠️ 기술 스택

- **Python 3.12+**
- **PyQt6** — GUI 및 오디오 재생 (`QMediaPlayer`)
- **yt-dlp** & **FFmpeg** — 유튜브 메타데이터 및 오디오 다운로드
- **faster-whisper** — AI 음성 인식 및 타임스탬프 생성
- **httpx** & **beautifulsoup4** — 썸네일 다운로드 및 참고 가사 크롤링

---

## 🐛 문제 해결

### `ModuleNotFoundError` 발생 시
```powershell
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### PowerShell 가상환경 활성화 오류 시
```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```
