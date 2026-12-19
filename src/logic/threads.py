import sys
import os
import subprocess
from PyQt6.QtCore import QThread, pyqtSignal


# ==========================================
# 가사 추출 스레드
# ==========================================
class ExtractionThread(QThread):
    """유튜브 URL 또는 로컬 파일에서 가사를 추출하는 백그라운드 스레드"""

    status_signal = pyqtSignal(str)                   # 상태 메시지
    finished_signal = pyqtSignal(str, str, str, str)  # video_id, title, audio_path, lrc_path
    progress_signal = pyqtSignal(int)                 # 진행률 (0-100)
    error_signal = pyqtSignal(str)                    # 에러 메시지
    info_signal = pyqtSignal(str, str, str)           # video_id, title, thumbnail_url

    def __init__(self, url, display_title=None, thumbnail_url=None, force_extract=False, custom_id=None, model_size="large-v3", language="ko"):
        super().__init__()
        self.url = url
        self.display_title = display_title
        self.video_id = None
        self.title = None
        self.audio_path = None
        self.lrc_path = None
        self.thumbnail_url = thumbnail_url
        self.force_extract = force_extract
        self.custom_id = custom_id
        self.model_size = model_size or "large-v3"
        self.language = language or "ko"
        self.process = None
        self.is_cancelled = False

    def _terminate_process_tree(self):
        """자식 프로세스(extractor.py 및 하위 ffmpeg 등)를 트리 단위로 안전 종료"""
        proc = self.process
        if not proc or proc.poll() is not None:
            return
        try:
            if sys.platform == "win32":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=0x08000000,
                    timeout=5,
                )
            else:
                proc.kill()
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def cancel(self):
        """가사 추출 프로세스 강제 취소"""
        self.is_cancelled = True
        self._terminate_process_tree()

    def run(self):
        """스레드 실행 함수"""
        explicit_errors = []
        raw_output_lines = []
        try:
            # 프로젝트 루트 디렉토리로부터 extractor.py 경로 설정
            current_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            extractor_path = os.path.join(current_dir, "extractor.py")

            if not os.path.exists(extractor_path):
                self.error_signal.emit(f"❌ 파일을 찾을 수 없음: {extractor_path}")
                return

            # 환경 변수 설정: PYTHONIOENCODING 및 HF_HUB_DISABLE_SYMLINKS 설정
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            env["HF_HUB_DISABLE_SYMLINKS"] = "1"
            env["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"

            # Windows의 경우 Registry에서 최신 PATH를 읽어와 합쳐줌 (FFmpeg 설치 후 재부팅/재실행 없이도 적용)
            if sys.platform == "win32":
                try:
                    import winreg
                    import ctypes

                    def expand_env_string(text):
                        buf_size = 32767
                        buffer = ctypes.create_unicode_buffer(buf_size)
                        ctypes.windll.kernel32.ExpandEnvironmentStringsW(text, buffer, buf_size)
                        return buffer.value

                    current_paths = env.get("PATH", "").split(";")
                    reg_paths = []

                    try:
                        with winreg.OpenKey(
                            winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
                        ) as key:
                            hklm_path, _ = winreg.QueryValueEx(key, "Path")
                            reg_paths.extend(expand_env_string(hklm_path).split(";"))
                    except Exception:
                        pass

                    try:
                        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment") as key:
                            hkcu_path, _ = winreg.QueryValueEx(key, "Path")
                            reg_paths.extend(expand_env_string(hkcu_path).split(";"))
                    except Exception:
                        pass

                    seen = set()
                    combined = []
                    for p in current_paths + reg_paths:
                        p = p.strip()
                        if p and p.lower() not in seen:
                            seen.add(p.lower())
                            combined.append(p)

                    env["PATH"] = ";".join(combined)
                except Exception as env_err:
                    print(f"DEBUG: Failed to reload Windows PATH from registry: {env_err}")

            # pythonw.exe로 부모가 실행된 경우 자식 프로세스의 stdout 출력을 읽을 수 없으므로 python.exe로 변환
            python_exe = sys.executable
            if python_exe.lower().endswith("pythonw.exe"):
                python_exe = python_exe[:-11] + "python.exe"
            elif python_exe.lower().endswith("pythonw"):
                python_exe = python_exe[:-7] + "python"

            command = [python_exe, "-u", extractor_path, self.url]
            if self.display_title:
                command.extend(["--title", self.display_title])
                command.extend(["--model", self.model_size, "--language", self.language])
                if self.thumbnail_url:
                    command.extend(["--thumbnail-url", self.thumbnail_url])
                if getattr(self, "force_extract", False):
                    command.append("--force")
                if getattr(self, "custom_id", None):
                    command.extend(["--custom-id", self.custom_id])
            else:
                command.append("--info-only")

            self.process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="ignore",
                bufsize=1,
                cwd=current_dir,
                env=env,
                creationflags=0x08000000 if sys.platform == "win32" else 0,
            )

            while True:
                if self.is_cancelled:
                    break
                line = self.process.stdout.readline()
                if not line and self.process.poll() is not None:
                    break
                line = line.strip()
                if not line:
                    continue

                print(f"DEBUG: {line}")

                if "[STATUS]" in line:
                    self.status_signal.emit(line.replace("[STATUS]", "").strip())
                elif "[PROGRESS]" in line:
                    try:
                        percent = int(float(line.replace("[PROGRESS]", "").strip()))
                        self.progress_signal.emit(percent)
                        self.status_signal.emit(f"🤖 AI 추출 중... {percent}%")
                    except ValueError:
                        pass
                elif "[ERROR]" in line:
                    explicit_errors.append(line.replace("[ERROR]", "").strip())
                elif "[VIDEO_ID]" in line:
                    self.video_id = line.replace("[VIDEO_ID]", "").strip()
                elif "[TITLE]" in line:
                    self.title = line.replace("[TITLE]", "").strip()
                elif "[THUMBNAIL_URL]" in line:
                    self.thumbnail_url = line.replace("[THUMBNAIL_URL]", "").strip()
                elif "[AUDIO_PATH]" in line:
                    self.audio_path = line.replace("[AUDIO_PATH]", "").strip()
                elif "[LYRICS_PATH]" in line:
                    self.lrc_path = line.replace("[LYRICS_PATH]", "").strip()
                else:
                    raw_output_lines.append(line)

            # 프로세스 종료 코드 확정 대기
            if self.is_cancelled:
                self._terminate_process_tree()
                try:
                    self.process.wait(timeout=3)
                except Exception:
                    pass
                return

            returncode = self.process.wait()

            if returncode == 0:
                if self.display_title:
                    if self.audio_path and self.lrc_path:
                        self.finished_signal.emit(self.video_id, self.title, self.audio_path, self.lrc_path)
                    else:
                        self.error_signal.emit("❌ 추출 완료 신호를 받았지만, 파일 경로가 누락되었습니다.")
                else:
                    if self.video_id and self.title:
                        self.info_signal.emit(self.video_id, self.title, self.thumbnail_url)
                    else:
                        self.error_signal.emit("❌ 정보 조회 완료 신호를 받았지만, ID 또는 제목이 누락되었습니다.")
            else:
                if explicit_errors:
                    self.error_signal.emit(f"❌ 오류: {explicit_errors[-1]}")
                elif raw_output_lines:
                    # Traceback 등 전체 맥락을 확인할 수 있도록 마지막 최대 8줄 전달
                    snippet = "\n".join(raw_output_lines[-8:])
                    self.error_signal.emit(f"❌ 오류 (코드: {returncode}):\n{snippet}")
                else:
                    self.error_signal.emit(f"❌ 알 수 없는 오류 (코드: {returncode})")
        except Exception as e:
            self.error_signal.emit(f"❌ 실행 중 에러: {str(e)}")
        finally:
            if self.process and self.process.stdout:
                try:
                    self.process.stdout.close()
                except Exception:
                    pass
