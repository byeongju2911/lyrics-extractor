import re
import os
import httpx
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, 
                             QLineEdit, QSlider, QDialog, QPlainTextEdit, QFileDialog, QApplication, QMenu, QAbstractButton, QStyle, QStyleOptionSlider, QProgressBar)
from PyQt6.QtCore import Qt, QEvent, QSize, pyqtSignal, QPoint, QObject, QThread, QPropertyAnimation, pyqtProperty, QEasingCurve, QRect, QTimer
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
    def __init__(self, text, parent=None, default_filename="lyrics.lrc"):
        super().__init__(parent)
        self.default_filename = default_filename or "lyrics.lrc"
        self.setWindowTitle("최종 확인 및 내보내기")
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
        self.copy_lrc_btn = QPushButton("LRC 복사")
        self.copy_lrc_btn.setFixedHeight(42)
        self.copy_lrc_btn.setStyleSheet("QPushButton { background-color: #2f2f32; color: #e0e0e0; border-radius: 6px; border: 1px solid #3f3f44; padding: 0 14px; } QPushButton:hover { background-color: #3e3e42; color: white; } QPushButton:pressed { background-color: #252526; }")
        self.copy_lrc_btn.clicked.connect(self.copy_lrc_text)

        self.copy_plain_btn = QPushButton("순수 가사 복사")
        self.copy_plain_btn.setToolTip("타임스탬프를 제거한 가사 텍스트만 복사합니다 (PPT·자막·악보용)")
        self.copy_plain_btn.setFixedHeight(42)
        self.copy_plain_btn.setStyleSheet("QPushButton { background-color: #2f2f32; color: #e0e0e0; border-radius: 6px; border: 1px solid #3f3f44; padding: 0 14px; } QPushButton:hover { background-color: #3e3e42; color: white; } QPushButton:pressed { background-color: #252526; }")
        self.copy_plain_btn.clicked.connect(self.copy_plain_lyrics)
        
        save_btn = QPushButton("파일로 저장")
        save_btn.setFixedHeight(42)
        save_btn.setStyleSheet("QPushButton { background-color: #007acc; color: white; font-weight: bold; border-radius: 6px; border: none; padding: 0 18px; } QPushButton:hover { background-color: #0098ff; } QPushButton:pressed { background-color: #005a9e; }")
        save_btn.clicked.connect(self.save_to_file)
        
        btn_layout.addWidget(self.copy_lrc_btn)
        btn_layout.addWidget(self.copy_plain_btn)
        btn_layout.addWidget(save_btn)
        layout.addLayout(btn_layout)

    def _flash_button_feedback(self, button, original_text, feedback_text="✅ 복사 완료!"):
        button.setText(feedback_text)
        QTimer.singleShot(1500, lambda: self._restore_button_text(button, original_text))

    @staticmethod
    def _restore_button_text(button, text):
        try:
            button.setText(text)
        except RuntimeError:
            pass

    @staticmethod
    def strip_timestamps(lrc_text):
        """LRC 텍스트에서 [MM:SS.CC] 타임스탬프를 제거한 순수 가사만 반환"""
        plain_lines = []
        for line in lrc_text.splitlines():
            cleaned = re.sub(r'^\s*\[\d{2}:\d{2}\.\d{2,3}\]\s*', '', line).strip()
            if cleaned:
                plain_lines.append(cleaned)
        return "\n".join(plain_lines)

    def copy_lrc_text(self):
        QApplication.clipboard().setText(self.text_edit.toPlainText())
        self._flash_button_feedback(self.copy_lrc_btn, "LRC 복사", "✓ 복사 완료")

    def copy_plain_lyrics(self):
        plain_text = self.strip_timestamps(self.text_edit.toPlainText())
        QApplication.clipboard().setText(plain_text)
        self._flash_button_feedback(self.copy_plain_btn, "순수 가사 복사", "✓ 복사 완료")
        
    def save_to_file(self):
        """파일로 저장"""
        path, _ = QFileDialog.getSaveFileName(self, "가사 저장", self.default_filename, "LRC (*.lrc);;Text (*.txt)")
        if path:
            content = self.strip_timestamps(self.text_edit.toPlainText()) if path.lower().endswith(".txt") else self.text_edit.toPlainText()
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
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
        self.jump_btn.setToolTip("이 위치부터 재생")
        self.jump_btn.setStyleSheet("QPushButton { background-color: #2f2f32; color: #8ab4d8; border-radius: 13px; font-size: 9px; border: none; } QPushButton:hover { background-color: #007acc; color: white; }")
        self.jump_btn.clicked.connect(lambda: self.editor.item_clicked(self.item))
        if is_guide:
            self.jump_btn.hide()

        # 타임스탬프 입력
        self.ts_input = QLineEdit(ts_clean)
        self.ts_input.setFixedWidth(92)
        self.ts_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ts_input.setStyleSheet("QLineEdit { background-color: #2b2b2e; color: #6cb4ee; border: none; border-radius: 4px; font-weight: bold; font-family: 'Consolas'; font-size: 12px; padding: 4px 20px 4px 4px; } QLineEdit:focus { background-color: #333338; }")
        self.ts_input.editingFinished.connect(self.sync_to_item)
        if is_guide:
            self.ts_input.hide()

        # 실시간 기입 버튼 (⏱) - ts_input 내부에 임베드 (Hover/Focus 시 노출)
        self.sync_time_btn = QPushButton("⏱", self.ts_input)
        self.sync_time_btn.setGeometry(68, 3, 20, 20)
        self.sync_time_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sync_time_btn.setToolTip("현재 재생 시각 입력")
        self.sync_time_btn.setStyleSheet("""
            QPushButton { 
                background-color: transparent; 
                color: #8ab4d8; 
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
        self.sync_time_btn.hide()

        # 마우스 트래킹 활성화 (호버 감지용)
        self.setMouseTracking(True)
        self.ts_input.setMouseTracking(True)

        # 상태 변수
        self.is_spacing_check_enabled = False
        self.spacing_errors = []
        self.is_search_highlight = False
        self._hover_controls = []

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

        # Hover/Focus 시에만 표시할 보조 버튼 등록 헬퍼 (숨김 상태에서도 영역 유지해 흔들림 방지)
        def register_hover_btn(btn):
            sp = btn.sizePolicy()
            sp.setRetainSizeWhenHidden(True)
            btn.setSizePolicy(sp)
            btn.hide()
            self._hover_controls.append(btn)

        # 개별 줄 미세 싱크 조정 버튼 (-0.1s / +0.1s)
        nudge_style = "QPushButton { background-color: #2f2f32; color: #aaa; border-radius: 4px; border: none; font-size: 11px; font-weight: bold; } QPushButton:hover { background-color: #45454a; color: white; } QPushButton:pressed { background-color: #252526; }"
        self.nudge_minus_btn = QPushButton("−")
        self.nudge_minus_btn.setFixedSize(20, 24)
        self.nudge_minus_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.nudge_minus_btn.setToolTip("이 줄 0.1초 당기기 (-0.1s)")
        self.nudge_minus_btn.setStyleSheet(nudge_style)
        self.nudge_minus_btn.clicked.connect(lambda: self.nudge_timestamp(-100))

        self.nudge_plus_btn = QPushButton("+")
        self.nudge_plus_btn.setFixedSize(20, 24)
        self.nudge_plus_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.nudge_plus_btn.setToolTip("이 줄 0.1초 미루기 (+0.1s)")
        self.nudge_plus_btn.setStyleSheet(nudge_style)
        self.nudge_plus_btn.clicked.connect(lambda: self.nudge_timestamp(100))

        if is_guide:
            self.nudge_minus_btn.hide()
            self.nudge_plus_btn.hide()
        else:
            register_hover_btn(self.nudge_minus_btn)
            register_hover_btn(self.nudge_plus_btn)

        layout.addWidget(self.jump_btn)
        layout.addWidget(self.nudge_minus_btn)
        layout.addWidget(self.ts_input)
        layout.addWidget(self.nudge_plus_btn)
        layout.addWidget(self.lyric_input, stretch=1)

        # 조작 버튼 (추가/삭제 - Hover/Focus 시에만 노출)
        btn_box = QHBoxLayout()
        btn_box.setSpacing(4)
        
        if not is_guide:
            row_action_style = "QPushButton { background-color: #2f2f32; color: #bbb; border-radius: 4px; border: none; font-size: 10px; } QPushButton:hover { background-color: #45454a; color: white; } QPushButton:pressed { background-color: #252526; }"
            if is_first:
                add_up_btn = QPushButton("▲+")
                add_up_btn.setFixedSize(26, 24)
                add_up_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                add_up_btn.setToolTip("위에 새 줄 추가")
                add_up_btn.setStyleSheet(row_action_style)
                add_up_btn.clicked.connect(lambda: self.editor.insert_new_line(self.item, above=True))
                register_hover_btn(add_up_btn)
                btn_box.addWidget(add_up_btn)

            add_down_btn = QPushButton("▼+")
            add_down_btn.setFixedSize(26, 24)
            add_down_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            add_down_btn.setToolTip("아래에 새 줄 추가")
            add_down_btn.setStyleSheet(row_action_style)
            add_down_btn.clicked.connect(lambda: self.editor.insert_new_line(self.item, above=False))
            register_hover_btn(add_down_btn)
            btn_box.addWidget(add_down_btn)
            
            del_btn = QPushButton("✕")
            del_btn.setFixedSize(26, 24)
            del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            del_btn.setToolTip("이 줄 삭제 (Ctrl+Z로 복구 가능)")
            del_btn.setStyleSheet("QPushButton { background-color: #2f2f32; color: #aaa; border-radius: 4px; border: none; font-size: 11px; font-weight: bold; } QPushButton:hover { background-color: #c0392b; color: white; }")
            del_btn.clicked.connect(lambda: self.editor.remove_line(self.item))
            register_hover_btn(del_btn)
            btn_box.addWidget(del_btn)
        
        layout.addLayout(btn_box)

    def _set_row_controls_visible(self, visible):
        if getattr(self, 'is_guide', False):
            return
        self.sync_time_btn.setVisible(visible)
        for btn in self._hover_controls:
            btn.setVisible(visible)

    def _has_row_focus(self):
        return self.ts_input.hasFocus() or self.lyric_input.hasFocus()

    def eventFilter(self, source, event):
        """입력 필드 포커스 및 키보드 줄 이동/Esc 탈출 이벤트 처리"""
        if getattr(self, 'is_guide', False):
            return super().eventFilter(source, event)

        if source in (self.ts_input, self.lyric_input) and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            mods = event.modifiers()
            # Alt/Ctrl 조합이 없는 순수 방향키/Enter/Esc만 줄 이동으로 처리
            if key == Qt.Key.Key_Escape:
                self.sync_to_item()
                source.clearFocus()
                self.editor.setFocus()
                return True
            if mods == Qt.KeyboardModifier.NoModifier:
                col = "ts" if source == self.ts_input else "lyric"
                if key == Qt.Key.Key_Up:
                    self.sync_to_item()
                    self.editor.focus_adjacent_lyric_row(self.item, -1, col=col)
                    return True
                elif key == Qt.Key.Key_Down:
                    self.sync_to_item()
                    self.editor.focus_adjacent_lyric_row(self.item, 1, col=col)
                    return True
                elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and source == self.lyric_input:
                    self.sync_to_item()
                    self.editor.focus_adjacent_lyric_row(self.item, 1, col="lyric")
                    return True
            
        if source in (self.ts_input, self.lyric_input):
            if event.type() == QEvent.Type.FocusIn:
                self._set_row_controls_visible(True)
                self.editor.on_row_focus(self.item)
            elif event.type() == QEvent.Type.FocusOut:
                if not self.underMouse() and not self._has_row_focus():
                    self._set_row_controls_visible(False)
                
        return super().eventFilter(source, event)

    def enterEvent(self, event):
        """마우스가 가사 행 범위 안으로 진입 시 보조 편집 버튼 노출"""
        self._set_row_controls_visible(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        """마우스가 가사 행 범위 밖으로 이탈 시 보조 편집 버튼 숨김"""
        if not self._has_row_focus():
            self._set_row_controls_visible(False)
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
            # 1-A. 단독어로 거의 쓰이지 않는 조사 분리 오류 (예: "사랑 을", "나 는", "주님 께서")
            strict_particles = r'은|는|을|를|의|에|에게|에서|으로|부터|까지|마저|조차|께|께서|한테|처럼|보다|마다|밖에'
            for m in re.finditer(rf'([가-힣]+)\s+({strict_particles})(?=\s|$|[^\w가-힣])', text):
                self.spacing_errors.append(f"'{m.group(1)} {m.group(2)}' -> '{m.group(1)}{m.group(2)}'")

            # 1-B. 관형사/명사로도 쓰이는 '이/가/로/와/과/도/만/요'는 뒤에 한글 명사가 오지 않는 문장 끝/구두점 앞에서만 검출
            # ("하나님 이 땅에", "만 왕의 왕" 같은 정상 표현 오탐 방지)
            context_particles = r'이|가|로|와|과|도|만|요'
            for m in re.finditer(rf'([가-힣]+)\s+({context_particles})(?=$|[,.!?])', text):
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

        # 대괄호 제거
        ts = ts.replace("[", "").replace("]", "").strip()

        def normalize_mm_ss_cs(m, s, cs):
            m += s // 60
            s = s % 60
            cs = max(0, min(99, cs))
            return f"{m:02d}:{s:02d}.{cs:02d}"

        # 1. 오직 숫자만 나열된 경우 (예: "15", "0120", "014250")
        if ts.isdigit():
            if len(ts) <= 2:
                return normalize_mm_ss_cs(0, int(ts), 0)
            elif len(ts) <= 4:
                return normalize_mm_ss_cs(int(ts[:-2]), int(ts[-2:]), 0)
            else:
                return normalize_mm_ss_cs(int(ts[:-4]), int(ts[-4:-2]), int(ts[-2:]))

        # 2. MM:SS.CC 또는 MM:SS.CCC (숫자만 허용, 선행 0 보존)
        m_full = re.match(r'^(\d+):(\d+)\.(\d+)$', ts)
        if m_full:
            m, s, frac = int(m_full.group(1)), int(m_full.group(2)), m_full.group(3)
            cs = int(frac) * 10 if len(frac) == 1 else int(frac[:2])
            return normalize_mm_ss_cs(m, s, cs)

        # 3. MM:SS
        m_min_sec = re.match(r'^(\d+):(\d+)$', ts)
        if m_min_sec:
            return normalize_mm_ss_cs(int(m_min_sec.group(1)), int(m_min_sec.group(2)), 0)

        # 4. SS.CC 또는 SS.CCC (예: "23.050" -> "00:23.05")
        m_sec_ms = re.match(r'^(\d+)\.(\d+)$', ts)
        if m_sec_ms:
            s, frac = int(m_sec_ms.group(1)), m_sec_ms.group(2)
            cs = int(frac) * 10 if len(frac) == 1 else int(frac[:2])
            return normalize_mm_ss_cs(0, s, cs)

        return "00:00.00"

    def nudge_timestamp(self, delta_ms):
        """이 줄의 타임스탬프를 delta_ms만큼 미세 조정 (-100ms / +100ms 등)"""
        if getattr(self, 'is_guide', False):
            return
        formatted = self._format_timestamp(self.ts_input.text())
        m = re.match(r'^(\d{2}):(\d{2})\.(\d{2})$', formatted)
        if not m:
            return
        total_ms = (int(m.group(1)) * 60 + int(m.group(2))) * 1000 + int(m.group(3)) * 10
        new_ms = max(0, total_ms + delta_ms)
        new_ts = self.editor.format_time(new_ms)
        self.ts_input.blockSignals(True)
        self.ts_input.setText(new_ts)
        self.ts_input.blockSignals(False)
        self.sync_to_item()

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

    def sync_to_item(self, allow_sort=True):
        """입력 값을 아이템에 동기화 (변경된 경우에만 Undo 기록 및 정렬/자동저장 수행)"""
        if getattr(self, 'is_guide', False):
            return False
            
        raw_ts = self.ts_input.text()
        formatted_ts = self._format_timestamp(raw_ts)
        
        self.ts_input.blockSignals(True)
        self.ts_input.setText(formatted_ts)
        self.ts_input.blockSignals(False)
        
        full_text = f"[{formatted_ts}] {self.lyric_input.text()}"
        if self.item.text() == full_text:
            return False

        if hasattr(self.editor, "_push_undo_state"):
            self.editor._push_undo_state()

        self.item.setText(full_text)
        
        if allow_sort:
            self.editor.sort_lyrics_by_time(scroll_to_edited=True)
        else:
            self.editor.update_lyrics_sync_data()
        self.editor._trigger_autosave()
        return True


# ==========================================
# 4. 프로젝트 리스트 아이템 위젯
# ==========================================
class ProjectItemWidget(QWidget):
    """프로젝트 리스트의 한 줄을 표시하고 상호작용하는 위젯"""
    rename_requested = pyqtSignal(str, str) # video_id, new_name
    delete_requested = pyqtSignal(str)      # video_id
    open_folder_requested = pyqtSignal(str) # video_id
    open_url_requested = pyqtSignal(str)    # video_id

    def __init__(self, text, video_id, thumbnail_url, parent=None, is_pending=False, video_data=None):
        super().__init__(parent)
        self.video_id = video_id
        self._rename_cancelled = False
        self.video_url = (video_data or {}).get("url", "")

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("background-color: transparent; color: #e0e0e0; font-weight: bold;")
        self.setToolTip(text)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 5, 5, 5)
        layout.setSpacing(10)

        # 썸네일 라벨 (64x36 슬림 16:9 비율로 제목 표시 폭 확대)
        self.thumbnail_label = QLabel()
        self.thumbnail_label.setFixedSize(64, 36)
        self.thumbnail_label.setStyleSheet("background-color: #2d2d2d; border-radius: 4px;")
        self.thumbnail_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # 이름 라벨 및 입력 필드
        self.name_label = QLabel(text)
        self.name_label.setToolTip(text)
        self.name_label.setMinimumWidth(0)
        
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
        self.name_input.installEventFilter(self)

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
        self.menu = None
        
        # 추출 중(pending) 항목이나 홈 항목에는 메뉴 버튼 없음
        if not is_pending and not is_home:
            self.menu_button = QPushButton("⋮")
            self.menu_button.setFixedSize(30, 30)
            self.menu_button.setStyleSheet("""
                QPushButton { font-size: 18px; border: none; border-radius: 15px; background-color: transparent; color: #e0e0e0; }
                QPushButton:hover { background-color: #3e3e42; color: white; }
            """)

            self.menu = QMenu(self)
            self.menu.setStyleSheet("QMenu { background-color: #2d2d2d; color: white; border: 1px solid #3d3d3d; } QMenu::item { padding: 6px 14px; } QMenu::item:selected { background-color: #007acc; }")

            open_folder_action = self.menu.addAction("📂 폴더 열기")
            open_folder_action.triggered.connect(lambda: self.open_folder_requested.emit(self.video_id))

            if self.video_url and self.video_url.startswith(("http://", "https://")):
                open_url_action = self.menu.addAction("🌐 유튜브 원본 열기")
                open_url_action.triggered.connect(lambda: self.open_url_requested.emit(self.video_id))

            self.menu.addSeparator()

            rename_action = self.menu.addAction("✏️ 이름 변경")
            rename_action.triggered.connect(self.start_rename)

            delete_action = self.menu.addAction("🗑️ 삭제")
            delete_action.triggered.connect(self.request_delete)

            self.menu_button.clicked.connect(self.show_menu)
            layout.addWidget(self.menu_button)

            # 항목 전체 우클릭 컨텍스트 메뉴 지원
            self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.customContextMenuRequested.connect(self._show_context_menu)

        # 썸네일 로드
        self.load_thumbnail(thumbnail_url)

    def _show_context_menu(self, pos):
        if self.menu:
            self.menu.exec(self.mapToGlobal(pos))

    def eventFilter(self, source, event):
        if source == self.name_input and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self._rename_cancelled = True
                self.name_input.hide()
                self.name_label.show()
                return True
        return super().eventFilter(source, event)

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

        # 스레드 정리 (성공 및 오류 모두에서 스레드 종료하여 누수 방지)
        self.worker.finished.connect(self.thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.worker.error.connect(self.thread.quit)
        self.worker.error.connect(self.worker.deleteLater)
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
        self._rename_cancelled = False
        self.name_label.hide()
        self.name_input.setText(self.name_label.text()) # 최신 텍스트로 설정
        self.name_input.show()
        self.name_input.selectAll()
        self.name_input.setFocus()

    def finish_rename(self):
        """이름 변경 완료 및 신호 발생"""
        if self._rename_cancelled:
            self._rename_cancelled = False
            self.name_input.hide()
            self.name_label.show()
            return

        new_name = self.name_input.text().strip()
        current_name = self.name_label.text()
        
        self.name_input.hide()
        self.name_label.show()

        if new_name and new_name != current_name:
            self.name_label.setText(new_name)
            self.name_label.setToolTip(new_name)
            self.setToolTip(new_name)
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
        self.name_input.returnPressed.connect(self.accept_name)

    def load_thumbnail(self, url):
        if not url:
            self.thumbnail_label.setText("썸네일을 찾을 수 없습니다.")
            return

        if os.path.isfile(url):
            pixmap = QPixmap(url)
            if not pixmap.isNull():
                scaled_pixmap = pixmap.scaledToWidth(max(300, self.width() - 30), Qt.TransformationMode.SmoothTransformation)
                self.thumbnail_label.setPixmap(scaled_pixmap)
                return

        if not url.startswith('http'):
            self.thumbnail_label.setText("썸네일을 찾을 수 없습니다.")
            return

        # UI 프리징 방지를 위해 백그라운드 스레드에서 비동기 로드
        self._thumb_thread = QThread()
        self._thumb_worker = ThumbnailLoader(url)
        self._thumb_worker.moveToThread(self._thumb_thread)

        app = QApplication.instance()
        if app is not None:
            if not hasattr(app, 'active_thumb_threads'):
                app.active_thumb_threads = set()
            app.active_thumb_threads.add(self._thumb_thread)
            self._thumb_thread.finished.connect(
                lambda t=self._thumb_thread: app.active_thumb_threads.remove(t)
                if t in app.active_thumb_threads else None
            )

        self._thumb_thread.started.connect(self._thumb_worker.run)
        self._thumb_worker.finished.connect(self._on_thumbnail_loaded)
        self._thumb_worker.error.connect(self._on_thumbnail_failed)

        self._thumb_worker.finished.connect(self._thumb_thread.quit)
        self._thumb_worker.finished.connect(self._thumb_worker.deleteLater)
        self._thumb_worker.error.connect(self._thumb_thread.quit)
        self._thumb_worker.error.connect(self._thumb_worker.deleteLater)
        self._thumb_thread.finished.connect(self._thumb_thread.deleteLater)

        self._thumb_thread.start()

    def _on_thumbnail_loaded(self, image_data):
        try:
            pixmap = QPixmap()
            if pixmap.loadFromData(image_data):
                scaled_pixmap = pixmap.scaledToWidth(max(300, self.width() - 30), Qt.TransformationMode.SmoothTransformation)
                self.thumbnail_label.setPixmap(scaled_pixmap)
            else:
                self.thumbnail_label.setText("썸네일 이미지를 표시할 수 없습니다.")
        except RuntimeError:
            pass

    def _on_thumbnail_failed(self, error_message):
        try:
            self.thumbnail_label.setText(f"썸네일 로드 실패:\n{error_message}")
        except RuntimeError:
            pass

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
        self.desc_label = QLabel("AI가 음성 주파수를 분석하여 실시간으로 가사와 시간 동기화 정보를 생성하고 있습니다.\n최초 실행 시 AI 모델 다운로드로 인해 시간이 더 소요될 수 있습니다.")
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
