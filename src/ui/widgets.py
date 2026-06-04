import re
import os
import httpx
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, 
                             QLineEdit, QSlider, QDialog, QPlainTextEdit, QFileDialog, QApplication, QMenu, QAbstractButton, QStyle, QStyleOptionSlider, QProgressBar)
from PyQt6.QtCore import Qt, QEvent, QSize, pyqtSignal, QPoint, QObject, QThread, QPropertyAnimation, pyqtProperty, QEasingCurve, QRect
from PyQt6.QtGui import QPixmap, QPainter, QColor, QPen


# ==========================================
# 0. 커스텀 스위치 위젯
# ==========================================
class ToggleSwitch(QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(38, 20)
        self._position = 0
        self._animation = QPropertyAnimation(self, b"position")
        self._animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._animation.setDuration(200)
        
    @pyqtProperty(float)
    def position(self):
        return self._position
        
    @position.setter
    def position(self, pos):
        self._position = pos
        self.update()
        
    def nextCheckState(self):
        super().nextCheckState()
        self._animation.setDirection(
            QPropertyAnimation.Direction.Forward if self.isChecked() else QPropertyAnimation.Direction.Backward
        )
        self._animation.setStartValue(0)
        self._animation.setEndValue(1)
        self._animation.start()
        
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        
        # 배경색 결정
        if self.isChecked():
            bg_color = QColor("#e67e22") # 주황색 (활성화)
        else:
            bg_color = QColor("#3e3e42") # 짙은 회색 (비활성화)
            
        # 배경 그리기
        rect = self.rect()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg_color)
        painter.drawRoundedRect(rect, int(rect.height() / 2), int(rect.height() / 2))
        
        # 썸(Thumb, 동그라미) 위치 계산
        thumb_radius = rect.height() / 2 - 2
        travel_distance = rect.width() - rect.height()
        thumb_x = 2 + travel_distance * self._position
        
        # 썸 그리기
        painter.setBrush(QColor("white"))
        painter.drawEllipse(QPoint(int(thumb_x + thumb_radius), int(rect.height() / 2)), int(thumb_radius), int(thumb_radius))

# ==========================================
# 1. 썸네일 로더 (백그라운드)
# ==========================================
class ThumbnailLoader(QObject):
    """백그라운드 스레드에서 썸네일을 다운로드하는 워커"""
    finished = pyqtSignal(bytes)
    error = pyqtSignal(str)

    def __init__(self, url, parent=None):
        super().__init__(parent)
        self.url = url

    def run(self):
        try:
            if not self.url or not self.url.startswith('http'):
                self.error.emit("유효하지 않은 URL")
                return

            with httpx.Client() as client:
                response = client.get(self.url, timeout=10)
                response.raise_for_status()
            self.finished.emit(response.content)
        except Exception as e:
            self.error.emit(str(e))

# ==========================================
# 1. 커스텀 슬라이더 (클릭 시 이동)
# ==========================================
class ClickableSlider(QSlider):
    """마우스 클릭으로 바로 이동 가능한 슬라이더"""
    def __init__(self, orientation):
        super().__init__(orientation)
        
    def _get_val_from_pos(self, pos):
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        
        # 슬라이더 그루브(groove)와 핸들(handle)의 실제 영역을 계산
        gr = self.style().subControlRect(QStyle.ComplexControl.CC_Slider, opt, QStyle.SubControl.SC_SliderGroove, self)
        hr = self.style().subControlRect(QStyle.ComplexControl.CC_Slider, opt, QStyle.SubControl.SC_SliderHandle, self)
        
        if self.orientation() == Qt.Orientation.Horizontal:
            span = gr.width() - hr.width()
            # 클릭한 마우스 좌표가 핸들의 '중앙'에 오도록 보정
            logical_pos = pos.x() - gr.x() - (hr.width() / 2.0)
            logical_pos = max(0, min(span, logical_pos))
            return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(logical_pos), int(span), opt.upsideDown)
        else:
            span = gr.height() - hr.height()
            logical_pos = pos.y() - gr.y() - (hr.height() / 2.0)
            logical_pos = max(0, min(span, logical_pos))
            return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(logical_pos), int(span), opt.upsideDown)
    
    def mousePressEvent(self, event):
        """마우스 클릭 처리"""
        if event.button() == Qt.MouseButton.LeftButton:
            self.sliderPressed.emit()
            val = self._get_val_from_pos(event.position())
            val = int(max(self.minimum(), min(self.maximum(), val)))
            self.setValue(val)
            self.sliderMoved.emit(val)
        else:
            super().mousePressEvent(event)
    
    def mouseMoveEvent(self, event):
        """마우스 드래그 처리"""
        if event.buttons() & Qt.MouseButton.LeftButton:
            val = self._get_val_from_pos(event.position())
            val = int(max(self.minimum(), min(self.maximum(), val)))
            self.setValue(val)
            self.sliderMoved.emit(val)
        else:
            super().mouseMoveEvent(event)
    
    def mouseReleaseEvent(self, event):
        """마우스 놓기 처리"""
        if event.button() == Qt.MouseButton.LeftButton:
            self.sliderReleased.emit()
        super().mouseReleaseEvent(event)




# ==========================================
# 2. 미리보기 및 저장 창
# ==========================================
class PreviewSaveDialog(QDialog):
    """최종 가사를 확인하고 저장하는 대화상자"""
    def __init__(self, text, parent=None):
        super().__init__(parent)
        self.setWindowTitle("최종 확인 및 저장")
        self.setMinimumSize(600, 700)
        self.setStyleSheet("background-color: #1e1e1e; color: #ffffff;")
        
        layout = QVBoxLayout(self)
        self.text_edit = QPlainTextEdit()
        self.text_edit.setPlainText(text)
        self.text_edit.setStyleSheet("""
            QPlainTextEdit { 
                background-color: #252526; color: #d4d4d4; border: 1px solid #333; 
                font-family: 'Consolas', monospace; font-size: 14px; padding: 15px; border-radius: 8px;
            }
        """)
        layout.addWidget(self.text_edit)
        
        btn_layout = QHBoxLayout()
        copy_btn = QPushButton("📋 전체 복사")
        copy_btn.setFixedHeight(45)
        copy_btn.setStyleSheet("QPushButton { background-color: #3e3e42; color: white; border-radius: 6px; border: none; } QPushButton:hover { background-color: #4e4e52; } QPushButton:pressed { background-color: #2e2e32; }")
        copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(self.text_edit.toPlainText()))
        
        save_btn = QPushButton("💾 파일로 저장하기")
        save_btn.setFixedHeight(45)
        save_btn.setStyleSheet("QPushButton { background-color: #007acc; color: white; font-weight: bold; border-radius: 6px; border: none; } QPushButton:hover { background-color: #0098ff; } QPushButton:pressed { background-color: #005a9e; }")
        save_btn.clicked.connect(self.save_to_file)
        
        btn_layout.addWidget(copy_btn)
        btn_layout.addWidget(save_btn)
        layout.addLayout(btn_layout)
        
    def save_to_file(self):
        """파일로 저장"""
        path, _ = QFileDialog.getSaveFileName(self, "가사 저장", "lyrics.lrc", "LRC (*.lrc)")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.text_edit.toPlainText())
            self.accept()


# ==========================================
# 3. 가사 줄 커스텀 위젯
# ==========================================
class LyricRowWidget(QWidget):
    """가사 한 줄을 표시하고 편집하는 위젯"""
    def __init__(self, text, item, editor, is_first=False):
        super().__init__()
        self.item = item
        self.editor = editor
        self.setFixedHeight(50)
        
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.bg_style = """
            LyricRowWidget { background-color: #252526; border-radius: 8px; border: 1px solid transparent; }
            LyricRowWidget:hover { background-color: #323233; border: 1px solid #3e3e40; }
        """
        self.highlight_style = """
            LyricRowWidget { background-color: #004b8d; border: 1px solid #3498db; border-radius: 8px; }
            LyricRowWidget:hover { background-color: #00569e; border: 1px solid #3498db; }
        """
        self.setStyleSheet(self.bg_style)
        
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 5, 10, 5)
        layout.setSpacing(8)

        # 타임스탬프와 가사 내용 파싱
        ts_match = re.search(r'\[(\d{2}:\d{2}\.\d{2,3})\]', text)
        is_guide = not ts_match
        self.is_guide = is_guide

        if is_guide:
            ts_clean = ""
            lyric_content = text
        else:
            ts_clean = ts_match.group(1) if ts_match else "00:00.00"
            lyric_content = text.split(']', 1)[-1].strip() if ']' in text else text

        # 이동 버튼 (▶)
        self.jump_btn = QPushButton("▶")
        self.jump_btn.setFixedSize(26, 26)
        self.jump_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.jump_btn.setStyleSheet("QPushButton { background-color: #3e3e42; color: #3498db; border-radius: 13px; font-size: 10px; border: none; } QPushButton:hover { background-color: #3498db; color: white; }")
        self.jump_btn.clicked.connect(lambda: self.editor.item_clicked(self.item))
        if is_guide:
            self.jump_btn.hide()

        # 타임스탬프 입력 (글씨 크기 12px 확대에 따른 가로 폭 95px 넉넉한 확장으로 텍스트 안 보임 버그 해결)
        self.ts_input = QLineEdit(ts_clean)
        self.ts_input.setFixedWidth(95) # 가용 너비 95px로 대폭 확장하여 00:00.00 8글자 100% 노출 보증
        self.ts_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ts_input.setStyleSheet("QLineEdit { background-color: #333; color: #3498db; border: none; border-radius: 4px; font-weight: bold; font-family: 'Consolas'; font-size: 12px; padding: 4px 22px 4px 4px; }")
        self.ts_input.editingFinished.connect(self.sync_to_item)
        if is_guide:
            self.ts_input.hide()

        # 실시간 기입 버튼 (⏱️) - ts_input 내부에 임베드
        self.sync_time_btn = QPushButton("⏱️", self.ts_input)
        self.sync_time_btn.setGeometry(71, 3, 20, 20) # 95px 너비에 맞춰 배치 (X=71)
        self.sync_time_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sync_time_btn.setStyleSheet("""
            QPushButton { 
                background-color: transparent; 
                color: #3498db; 
                border-radius: 3px; 
                font-size: 11px; 
                border: none; 
                padding: 0px;
                margin: 0px;
                text-align: center;
            } 
            QPushButton:hover { 
                color: #ffffff; 
                background-color: #3e3e42;
            }
            QPushButton:pressed {
                background-color: #2e2e32;
            }
        """)
        self.sync_time_btn.clicked.connect(self.sync_current_playback_time)
        self.sync_time_btn.hide() # 기본적으로 숨김 처리 (호버/포커스 시 노출)
        if is_guide:
            self.sync_time_btn.hide()

        # 마우스 트래킹 활성화 (호버 감지용)
        self.setMouseTracking(True)
        self.ts_input.setMouseTracking(True)

        # 상태 변수
        self.is_spacing_check_enabled = False
        self.spacing_errors = []
        self.is_search_highlight = False

        # 가사 내용 입력
        self.lyric_input = QLineEdit(lyric_content)
        if is_guide:
            self.lyric_input.setStyleSheet("QLineEdit { background-color: transparent; color: #888888; border: none; padding: 5px 5px 5px 12px; font-size: 14px; font-style: italic; }")
            self.lyric_input.setReadOnly(True)
            self.lyric_input.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        else:
            self._update_input_style()
            self.lyric_input.editingFinished.connect(self.sync_to_item)
            self.lyric_input.textChanged.connect(self._check_spacing)
        
        self.ts_input.installEventFilter(self)
        self.lyric_input.installEventFilter(self)

        layout.addWidget(self.jump_btn)
        layout.addWidget(self.ts_input)
        layout.addWidget(self.lyric_input, stretch=1)

        # 조작 버튼 (추가/삭제)
        btn_box = QHBoxLayout()
        btn_box.setSpacing(4)
        
        if not is_guide:
            if is_first:
                add_up_btn = QPushButton("▲+")
                add_up_btn.setFixedSize(28, 26)
                add_up_btn.setStyleSheet("QPushButton { background-color: #3e3e42; color: #aaa; border-radius: 4px; border: none; font-size: 9px; } QPushButton:hover { background-color: #4e4e52; color: white; } QPushButton:pressed { background-color: #2e2e32; }")
                add_up_btn.clicked.connect(lambda: self.editor.insert_new_line(self.item, above=True))
                btn_box.addWidget(add_up_btn)

            add_down_btn = QPushButton("▼+")
            add_down_btn.setFixedSize(28, 26)
            add_down_btn.setStyleSheet("QPushButton { background-color: #3e3e42; color: #aaa; border-radius: 4px; border: none; font-size: 9px; } QPushButton:hover { background-color: #4e4e52; color: white; } QPushButton:pressed { background-color: #2e2e32; }")
            add_down_btn.clicked.connect(lambda: self.editor.insert_new_line(self.item, above=False))
            btn_box.addWidget(add_down_btn)
            
            del_btn = QPushButton("🗑️")
            del_btn.setFixedSize(28, 26)
            del_btn.setStyleSheet("QPushButton { background-color: #3e3e42; border-radius: 4px; border: none; font-size: 12px; } QPushButton:hover { background-color: #e74c3c; }")
            del_btn.clicked.connect(lambda: self.editor.remove_line(self.item))
            btn_box.addWidget(del_btn)
        
        layout.addLayout(btn_box)

    def eventFilter(self, source, event):
        """입력 필드 포커스 이벤트 처리"""
        # 가이드 모드일 때는 포커스 이벤트 스킵
        if getattr(self, 'is_guide', False):
            return super().eventFilter(source, event)
            
        if source == self.ts_input:
            if event.type() == QEvent.Type.FocusIn:
                self.sync_time_btn.show()
                self.editor.on_row_focus(self.item)
            elif event.type() == QEvent.Type.FocusOut:
                # QTimer 딜레이를 쓰지 않고, 마우스가 현재 위젯 영역 밖일 때만 즉시 숨김으로써
                # 이벤트 루프 프리징 버그(0.5초 프리징)를 물리적으로 완벽히 예방합니다.
                if not self.underMouse():
                    self.sync_time_btn.hide()
        elif source == self.lyric_input:
            if event.type() == QEvent.Type.FocusIn:
                self.editor.on_row_focus(self.item)
                
        return super().eventFilter(source, event)

    def enterEvent(self, event):
        """마우스가 가사 행 범위 안으로 진입 시 ⏱️ 버튼 즉시 노출"""
        if not getattr(self, 'is_guide', False):
            self.sync_time_btn.show()
        super().enterEvent(event)

    def leaveEvent(self, event):
        """마우스가 가사 행 범위 밖으로 이탈 시 ⏱️ 버튼 즉시 숨김"""
        if not getattr(self, 'is_guide', False):
            # 입력 포커스가 ⏱️ 버튼이 들어있는 ts_input에 꽂혀 있을 때는 편의를 위해 계속 노출
            if not self.ts_input.hasFocus():
                self.sync_time_btn.hide()
        super().leaveEvent(event)

    def set_highlight(self, active):
        """강조 표시 설정"""
        # 가이드 모드일 때는 하이라이트 하지 않음
        if getattr(self, 'is_guide', False):
            return
        self.setStyleSheet(self.highlight_style if active else self.bg_style)

    def set_search_highlight(self, active):
        """검색 결과 단독 강조 표시"""
        if getattr(self, 'is_guide', False):
            return
        self.is_search_highlight = active
        self._update_input_style()

    def set_spacing_check_enabled(self, enabled):
        """띄어쓰기 검사 토글 설정"""
        self.is_spacing_check_enabled = enabled
        self._check_spacing()

    def _check_spacing(self):
        """로컬 휴리스틱 규칙 기반 띄어쓰기 오류 검출"""
        if getattr(self, 'is_guide', False): return
        
        self.spacing_errors = []
        if self.is_spacing_check_enabled:
            text = self.lyric_input.text()
            # 1. 조사 분리 오류 (예: "사랑을 하 는", "나 는")
            matches = re.finditer(r'([가-힣]+)\s+(은|는|이|가|을|를|의|에|에게|에서|로|으로|와|과|도|만|부터|까지|마저|조차|요)(?=\s|$|\W)', text)
            for m in matches:
                self.spacing_errors.append(f"'{m.group(1)} {m.group(2)}' -> '{m.group(1)}{m.group(2)}'")
                
            # 2. 띄어쓰기 없이 너무 긴 단어
            words = text.split()
            for w in words:
                clean_w = re.sub(r'[^가-힣]', '', w)
                if len(clean_w) >= 8:
                    self.spacing_errors.append(f"'{w}' (너무 김, 띄어쓰기 필요 의심)")
        
        self._update_input_style()

    def _update_input_style(self):
        """검색 하이라이트와 띄어쓰기 오류 밑줄을 조합하여 적용"""
        if getattr(self, 'is_guide', False): return
        
        base_style = "QLineEdit { color: #ffffff; padding: 5px; font-size: 14px; border-radius: 4px; "
        
        if self.is_search_highlight:
            base_style += "background-color: rgba(230, 126, 34, 0.2); border: 1px solid #e67e22; "
        else:
            base_style += "background-color: transparent; border: none; "
            
        if self.is_spacing_check_enabled and self.spacing_errors:
            # 띄어쓰기 오류가 있으면 밑줄 추가 (빨간색 바텀 보더)
            base_style += "border-bottom: 2px solid #e74c3c; "
            if not self.is_search_highlight:
                base_style += "background-color: rgba(231, 76, 60, 0.1); "
                
        base_style += "}"
        self.lyric_input.setStyleSheet(base_style)
        
        if self.is_spacing_check_enabled and self.spacing_errors:
            self.lyric_input.setToolTip("⚠️ 띄어쓰기 오류 의심:\n" + "\n".join(self.spacing_errors))
        else:
            self.lyric_input.setToolTip("")

    def _format_timestamp(self, ts_text):
        """사용자가 어설프게 입력한 타임스탬프 텍스트를 표준 MM:SS.CC 폼으로 자동 교정"""
        ts = ts_text.strip()
        if not ts:
            return "00:00.00"
            
        # 대괄호가 있으면 제거
        ts = ts.replace("[", "").replace("]", "")
        
        # 1. 오직 숫자만 나열된 경우 (예: "014250" -> "01:42.50")
        if ts.isdigit():
            if len(ts) <= 2:
                # 초만 입력 (예: "15" -> "00:15.00")
                sec = int(ts)
                return f"{sec//60:02d}:{sec%60:02d}.00"
            elif len(ts) <= 4:
                # 분초 입력 (예: "0120" -> "01:20.00")
                m = int(ts[:-2])
                s = int(ts[-2:])
                return f"{m:02d}:{s:02d}.00"
            else:
                # 전체 나열 (예: "014250" -> "01:42.50")
                m = int(ts[:-4])
                s = int(ts[-4:-2])
                ms = int(ts[-2:])
                return f"{m:02d}:{s:02d}.{ms:02d}"

        # 2. 기호 파싱 및 보정
        parts = re.split(r'[:.]', ts)
        
        # 예: "1:23" (소수점 없는 경우) -> ["1", "23"] -> 01:23.00
        if len(parts) == 2 and '.' not in ts and ':' in ts:
            try:
                m, s = int(parts[0]), int(parts[1])
                return f"{m:02d}:{s:02d}.00"
            except ValueError:
                pass
            
        # 예: "23.50" (초.밀리초만 적은 경우) -> ["23", "50"]
        if len(parts) == 2 and '.' in ts and ':' not in ts:
            try:
                s, ms = int(parts[0]), int(parts[1])
                ms_str = f"{ms:02d}" if len(parts[1]) >= 2 else f"{ms}0"
                return f"{s//60:02d}:{s%60:02d}.{ms_str[:2]}"
            except ValueError:
                pass
            
        # 표준 3단계 분할 ["MM", "SS", "CC"]
        if len(parts) >= 2:
            try:
                m = int(parts[0]) if len(parts) == 3 else 0
                s = int(parts[1]) if len(parts) == 3 else int(parts[0])
                ms_raw = parts[2] if len(parts) == 3 else parts[1]
                
                # 초가 60초 이상이면 분 단위로 환산
                if s >= 60:
                    m += s // 60
                    s = s % 60
                    
                if len(ms_raw) == 1:
                    ms_str = ms_raw + "0"
                elif len(ms_raw) >= 2:
                    ms_str = ms_raw[:2]
                else:
                    ms_str = "00"
                    
                return f"{m:02d}:{s:02d}.{ms_str}"
            except ValueError:
                pass

        return "00:00.00"

    def sync_current_playback_time(self):
        """현재 오디오 재생 시각을 타임스탬프 창에 즉시 동기화 기입"""
        if getattr(self, 'is_guide', False):
            return
        has_audio = not self.editor.player.source().isEmpty()
        current_pos = self.editor.player.position()
        if has_audio and current_pos >= 0:
            formatted_ts = self.editor.format_time(current_pos)
            self.ts_input.setText(formatted_ts)
            self.sync_to_item()
            self.editor.status_label.setText(f"⏱️ 현재 재생 시각({formatted_ts})이 가사에 성공적으로 동기화 기입되었습니다.")

    def sync_to_item(self):
        """입력 값을 아이템에 동기화"""
        if getattr(self, 'is_guide', False):
            return
            
        # [시간 폼 자동 완성 패치] 입력 완료 시 표준 포맷으로 자동 변환 성형
        raw_ts = self.ts_input.text()
        formatted_ts = self._format_timestamp(raw_ts)
        
        # 위젯 입력창 텍스트 업데이트 (차단 루프 방지를 위해 신호 잠시 차단)
        self.ts_input.blockSignals(True)
        self.ts_input.setText(formatted_ts)
        self.ts_input.blockSignals(False)
        
        full_text = f"[{formatted_ts}] {self.lyric_input.text()}"
        self.item.setText(full_text)
        
        # [자동 정렬 패치] 동기화 후 시간 정렬 및 리스트 갱신 진행
        self.editor.sort_lyrics_by_time()
        self.editor._trigger_autosave()


# ==========================================
# 4. 프로젝트 리스트 아이템 위젯
# ==========================================
class ProjectItemWidget(QWidget):
    """프로젝트 리스트의 한 줄을 표시하고 상호작용하는 위젯"""
    rename_requested = pyqtSignal(str, str) # video_id, new_name
    delete_requested = pyqtSignal(str)      # video_id

    def __init__(self, text, video_id, thumbnail_url, parent=None, is_pending=False, video_data=None):
        super().__init__(parent)
        self.video_id = video_id

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("background-color: transparent; color: #e0e0e0; font-weight: bold;")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 5, 5, 5)
        layout.setSpacing(10)

        # 썸네일 라벨
        self.thumbnail_label = QLabel()
        self.thumbnail_label.setFixedSize(80, 45)
        self.thumbnail_label.setStyleSheet("background-color: #2d2d2d; border-radius: 4px;")
        self.thumbnail_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # 이름 라벨 및 입력 필드
        self.name_label = QLabel(text)
        
        # 날짜 정보 추가
        self.date_label = QLabel()
        self.date_label.setStyleSheet("color: #888888; font-size: 11px; font-weight: normal; margin-top: -2px;")
        self.date_label.hide()
        
        if video_data:
            downloaded = video_data.get('downloaded_at', '')
            updated = video_data.get('updated_at', '')
            
            # 2026-05-28 12:34:56 형태에서 YYYY-MM-DD HH:MM 까지만 추출
            if updated and len(updated) >= 16: updated = updated[:16]
            if downloaded and len(downloaded) >= 16: downloaded = downloaded[:16]
            
            date_text = ""
            if updated:
                date_text += f"수정: {updated}"
            elif downloaded:
                date_text += f"다운로드: {downloaded}"
                
            if date_text:
                self.date_label.setText(date_text)
                self.date_label.show()
                
        self.name_input = QLineEdit(text)
        self.name_input.setStyleSheet("background-color: #2d2d2d; border: 1px solid #007acc; color: white; padding: 6px 8px; border-radius: 4px;")
        self.name_input.hide()
        self.name_input.editingFinished.connect(self.finish_rename)

        # 이름 영역 컨테이너
        name_container = QWidget()
        name_layout = QVBoxLayout(name_container)
        name_layout.setContentsMargins(0, 0, 0, 0)
        name_layout.setSpacing(2)
        name_layout.addWidget(self.name_label)
        name_layout.addWidget(self.date_label)
        name_layout.addWidget(self.name_input)

        layout.addWidget(self.thumbnail_label)
        layout.addWidget(name_container, stretch=1)

        is_home = (video_id == "__home__")
        
        # 추출 중(pending) 항목이나 홈 항목에는 메뉴 버튼 없음
        if not is_pending and not is_home:
            self.menu_button = QPushButton("⋮")
            self.menu_button.setFixedSize(30, 30)
            self.menu_button.setStyleSheet("""
                QPushButton { font-size: 18px; border: none; border-radius: 15px; background-color: transparent; color: #e0e0e0; }
                QPushButton:hover { background-color: #3e3e42; color: white; }
            """)

            self.menu = QMenu(self)
            self.menu.setStyleSheet("QMenu { background-color: #2d2d2d; color: white; border: none; } QMenu::item:selected { background-color: #007acc; }")
            rename_action = self.menu.addAction("✏️ 이름 변경")
            rename_action.triggered.connect(self.start_rename)

            delete_action = self.menu.addAction("🗑️ 삭제")
            delete_action.triggered.connect(self.request_delete)

            self.menu_button.clicked.connect(self.show_menu)
            layout.addWidget(self.menu_button)

        # 썸네일 로드
        self.load_thumbnail(thumbnail_url)

    def load_thumbnail(self, url):
        """썸네일 로드: 로컬 파일이면 직접 읽고, URL이면 비동기 다운로드"""
        if self.video_id == "__home__":
            self.thumbnail_label.setText("🏠")
            self.thumbnail_label.setStyleSheet("background-color: #2d2d2d; border-radius: 4px; font-size: 20px; color: #3498db; font-weight: bold;")
            return
            
        if not url:
            return

        # 로컬 파일 경로인 경우 직접 로드 시도
        if os.path.isfile(url):
            try:
                pixmap = QPixmap(url)
                if not pixmap.isNull():
                    scaled = pixmap.scaled(self.thumbnail_label.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
                    self.thumbnail_label.setPixmap(scaled)
                    return # 로컬 로드 성공 시 종료
            except Exception:
                pass
        
        # 파일이 없거나 로드 실패 시, http:// 로 시작하면 비동기 다운로드 시도
        if not url.startswith('http'):
            return
            
        # HTTP URL인 경우 비동기 다운로드
        self.thread = QThread()
        self.worker = ThumbnailLoader(url)
        self.worker.moveToThread(self.thread)

        # 프로그램 강제 종료 방지: 스레드가 백그라운드에서 돌고 있을 때 위젯이 삭제되면 QThread가 삭제되어 crash가 남. GC 방지 처리.
        app = QApplication.instance()
        if not hasattr(app, 'active_thumb_threads'):
            app.active_thumb_threads = set()
        app.active_thumb_threads.add(self.thread)
        self.thread.finished.connect(lambda t=self.thread: app.active_thumb_threads.remove(t) if t in app.active_thumb_threads else None)

        self.thread.started.connect(self.worker.run)
        self.worker.finished.connect(self.set_thumbnail)
        self.worker.error.connect(self.on_thumbnail_error)

        # 스레드 정리
        self.worker.finished.connect(self.thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread.deleteLater)
        
        self.thread.start()

    def set_thumbnail(self, image_data):
        """다운로드된 이미지 데이터로 썸네일 설정"""
        try:
            pixmap = QPixmap()
            pixmap.loadFromData(image_data)
            
            # 라벨 크기에 맞게 이미지 스케일링
            scaled_pixmap = pixmap.scaled(self.thumbnail_label.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            self.thumbnail_label.setPixmap(scaled_pixmap)
        except RuntimeError:
            pass # 위젯이 부모에 의해 이미 삭제(clear)된 경우 무시합니다.

    def on_thumbnail_error(self, error_message):
        """썸네일 로드 실패 시 처리"""
        try:
            # 간단하게 'X' 표시
            self.thumbnail_label.setText("X")
            print(f"썸네일 로드 오류 ({self.video_id}): {error_message}")
        except RuntimeError:
            pass # 위젯이 부모에 의해 이미 삭제(clear)된 경우 무시합니다.

    def show_menu(self):
        """메뉴 버튼 아래에 컨텍스트 메뉴 표시"""
        button_pos = self.menu_button.mapToGlobal(QPoint(0, 0))
        y_pos = button_pos.y() + self.menu_button.height()
        self.menu.exec(QPoint(button_pos.x(), y_pos))

    def start_rename(self):
        """이름 변경 모드 시작"""
        self.name_label.hide()
        self.name_input.setText(self.name_label.text()) # 최신 텍스트로 설정
        self.name_input.show()
        self.name_input.selectAll()
        self.name_input.setFocus()

    def finish_rename(self):
        """이름 변경 완료 및 신호 발생"""
        new_name = self.name_input.text().strip()
        current_name = self.name_label.text()
        
        self.name_input.hide()
        self.name_label.show()

        if new_name and new_name != current_name:
            self.name_label.setText(new_name)
            self.rename_requested.emit(self.video_id, new_name)
        else:
            # 이름이 비어있거나 변경되지 않았으면, 라벨을 원래대로 복구
            self.name_label.setText(current_name)

    def request_delete(self):
        """삭제 요청 신호 발생"""
        self.delete_requested.emit(self.video_id)

    def text(self):
        """위젯의 현재 텍스트(이름) 반환"""
        return self.name_label.text()

# ==========================================
# 5. 새 프로젝트 이름 및 썸네일 확인 다이얼로그
# ==========================================
class ProjectNameDialog(QDialog):
    """썸네일을 보여주고 프로젝트 이름을 입력받는 다이얼로그"""
    def __init__(self, original_title, thumbnail_url, parent=None):
        super().__init__(parent)
        self.setWindowTitle("프로젝트 생성")
        self.setMinimumWidth(400)
        self.setStyleSheet("background-color: #1e1e1e; color: #ffffff;")

        self.new_name = original_title
        
        layout = QVBoxLayout(self)
        layout.setSpacing(15)

        # 썸네일
        self.thumbnail_label = QLabel("썸네일 로딩 중...")
        self.thumbnail_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumbnail_label.setMinimumHeight(200)
        self.thumbnail_label.setStyleSheet("background-color: #2d2d2d; border-radius: 8px;")
        layout.addWidget(self.thumbnail_label)
        
        self.load_thumbnail(thumbnail_url)

        # 이름 입력
        input_layout = QVBoxLayout()
        input_layout.setSpacing(5)
        name_label = QLabel("프로젝트 이름:")
        name_label.setStyleSheet("font-weight: bold;")
        self.name_input = QLineEdit(original_title)
        self.name_input.setStyleSheet("background-color: #2d2d2d; border: 1px solid #3d3d3d; color: white; padding: 10px; border-radius: 6px;")
        self.name_input.selectAll()
        input_layout.addWidget(name_label)
        input_layout.addWidget(self.name_input)
        layout.addLayout(input_layout)

        # 버튼
        btn_layout = QHBoxLayout()
        self.ok_button = QPushButton("✅ 확인")
        self.ok_button.setStyleSheet("QPushButton { background-color: #007acc; color: white; font-weight: bold; border-radius: 6px; padding: 10px; border: none; } QPushButton:hover { background-color: #0098ff; } QPushButton:pressed { background-color: #005a9e; }")
        self.cancel_button = QPushButton("❌ 취소")
        self.cancel_button.setStyleSheet("QPushButton { background-color: #3e3e42; color: white; border-radius: 6px; padding: 10px; border: none; } QPushButton:hover { background-color: #4e4e52; } QPushButton:pressed { background-color: #2e2e32; }")
        
        btn_layout.addStretch()
        btn_layout.addWidget(self.ok_button)
        btn_layout.addWidget(self.cancel_button)
        layout.addLayout(btn_layout)

        self.ok_button.clicked.connect(self.accept_name)
        self.cancel_button.clicked.connect(self.reject)

    def load_thumbnail(self, url):
        if not url or not url.startswith('http'):
            self.thumbnail_label.setText("썸네일을 찾을 수 없습니다.")
            return
            
        try:
            # 여기서는 동기적으로 로드해도 괜찮습니다 (다이얼로그가 모달이기 때문)
            # 응답 지연 시 UI 버벅임(프리징) 방지를 위해 timeout을 짧게 설정합니다.
            with httpx.Client() as client:
                response = client.get(url, timeout=2.0)
                response.raise_for_status() # 오류 발생 시 예외 발생
            
            pixmap = QPixmap()
            pixmap.loadFromData(response.content)
            
            # 너비에 맞춰 스케일링
            scaled_pixmap = pixmap.scaledToWidth(self.width() - 30, Qt.TransformationMode.SmoothTransformation)
            self.thumbnail_label.setPixmap(scaled_pixmap)

        except (httpx.RequestError, httpx.HTTPStatusError) as e:
            self.thumbnail_label.setText(f"썸네일 로드 실패:\n{e}")
        except Exception as e:
            self.thumbnail_label.setText(f"알 수 없는 오류:\n{e}")

    def accept_name(self):
        self.new_name = self.name_input.text().strip()
        if not self.new_name:
            # 이름이 비어있으면 기본값으로 되돌림 (선택)
            # 또는 오류 메시지 표시
            return
        self.accept()

    def get_name(self):
        return self.new_name


# ==========================================
# 6. 가사 추출 진행률 표시 위젯
# ==========================================
class ExtractionProgressWidget(QWidget):
    """가사 추출 진행률과 상태를 메인 영역에 아름답게 표시하는 위젯"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("background-color: #1e1e1e; border-radius: 12px;")
        
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(20)
        
        # 큰 로딩 이모지 / 아이콘
        self.icon_label = QLabel("🤖")
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setStyleSheet("font-size: 64px; color: #007acc;")
        
        # 큰 퍼센트 수치 표시
        self.percent_label = QLabel("0%")
        self.percent_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.percent_label.setStyleSheet("font-size: 48px; font-weight: bold; color: white; font-family: 'Consolas', 'Segoe UI';")
        
        # 상태 메시지
        self.status_label = QLabel("추출 준비 중...")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("font-size: 15px; color: #3498db; font-weight: bold; min-width: 400px; line-height: 1.5;")
        
        # 멋진 가로 프로그레스 바
        self.bar = QProgressBar()
        self.bar.setFixedHeight(8)
        self.bar.setFixedWidth(360)
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setStyleSheet("""
            QProgressBar {
                border: none;
                background-color: #2d2d2d;
                border-radius: 4px;
            }
            QProgressBar::chunk {
                background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #007acc, stop:1 #0098ff);
                border-radius: 4px;
            }
        """)
        
        # 부연 설명
        self.desc_label = QLabel("AI가 음성 주파수를 분석하여 실시간으로 가사와 시간 동기화 정보를 생성하고 있습니다.\\n최초 실행 시 AI 모델 다운로드로 인해 시간이 더 소요될 수 있습니다.")
        self.desc_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.desc_label.setWordWrap(True)
        self.desc_label.setStyleSheet("font-size: 12px; color: #777; line-height: 1.6;")
        
        layout.addStretch()
        layout.addWidget(self.icon_label)
        layout.addWidget(self.percent_label)
        layout.addWidget(self.bar)
        layout.addWidget(self.status_label)
        layout.addWidget(self.desc_label)
        layout.addStretch()
        
    def set_progress(self, percent):
        """진행률(%) 업데이트"""
        self.percent_label.setText(f"{percent}%")
        self.bar.setValue(percent)
        
        # 퍼센트에 따라 이모지 변화 (시각적 재미 요소)
        if percent < 3:
            self.icon_label.setText("📥") # 다운로드 중
        elif percent < 15:
            self.icon_label.setText("🤖") # AI 로딩
        elif percent < 90:
            self.icon_label.setText("✍️") # 받아쓰기 중
        else:
            self.icon_label.setText("✨") # 거의 완료
            
    def set_status(self, status_text):
        """진행 상태 메시지 업데이트"""
        self.status_label.setText(status_text)
