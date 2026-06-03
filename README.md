# QuickLRC Pro - 가사 에디터

유튜브 영상에서 자동으로 가사를 추출하고 편집할 수 있는 LRC 편집자입니다.

## 🚀 빠른 시작

### 첫 번째 실행 (처음만)
```powershell
# 프로젝트 폴더로 이동
cd d:\_projects\05.\ 가사추출기

# 의존성 설치 (이미 설치되어 있음)
pip install PyQt6
```

### 프로그램 실행

**방법 1: PowerShell에서 실행** (추천)
```powershell
cd d:\_projects\05.\ 가사추출기
.\venv\Scripts\Activate.ps1  # 가상환경 활성화
python editor.py
```

**방법 2: 배치 파일 더블클릭**
- `run.bat` 파일을 더블클릭하면 자동으로 실행됩니다.

**방법 3: PowerShell 스크립트**
```powershell
cd d:\_projects\05.\ 가사추출기
.\run.ps1
```

---

## 📁 프로젝트 구조

```
📁 05. 가사추출기/
├── 📄 editor.py          # 메인 애플리케이션 (UI, 기능 로직)
├── 📄 widgets.py         # 커스텀 위젯 (슬라이더, 미리보기, 가사 줄)
├── 📄 threads.py         # 백그라운드 스레드 (가사 추출)
├── 📄 extractor.py       # 가사 추출 엔진 (AI 기반)
├── 📄 draft_lyrics.lrc   # 임시 가사 파일
├── 📄 run.bat            # 실행 배치 파일 (Windows)
├── 📄 run.ps1            # 실행 PowerShell 스크립트
├── 📄 README.md          # 이 파일
├── 🔁 venv/              # Python 가상환경
└── 🔁 __pycache__/       # 파이썬 컴파일 캐시
```

---

## ✨ 주요 기능

- 🎵 **유튜브 URL에서 자동 가사 추출** (AI 기반)
- ✏️ **가사 직접 편집** (시간 스탬프 조정 가능)
- ⏯️ **내장 음악 플레이어** (배속 조절, 음량 조절)
- 💾 **LRC 파일로 저장** (표준 형식)
- 🎯 **실시간 가사 강조 표시** (재생 시간에 따라 자동 동기화)

---

## 🛠️ 기술 스택

- **Python 3.13.5**
- **PyQt6** - GUI 프레임워크
- **기타** - subprocess (외부 프로세스 제어)

---

## 📝 사용 방법

1. **URL 입력**
   - YouTube 링크를 입력 필드에 붙여넣기

2. **가사 추출**
   - "🚀 가사 추출" 버튼 클릭
   - AI가 자동으로 가사 추출

3. **가사 편집**
   - 각 줄의 시간과 내용을 수정
   - ▼+ 버튼으로 줄 추가, 🗑️ 버튼으로 삭제

4. **미리보기 및 저장**
   - "✨ 미리보기 및 저장" 버튼 클릭
   - 최종 확인 후 LRC 파일로 저장

---

## 🐛 문제 해결

### "ModuleNotFoundError: No module named 'PyQt6'"
```powershell
pip install PyQt6
```

### 가상환경 활성화 오류
```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

---

## 📞 개발자

- 프로젝트: **QuickLRC Pro**
- 버전: **1.0**
- 마지막 수정: 2026년 3월 16일

---

## 📄 라이센스

개인 프로젝트
