import sys
import os
import re
import html
import hashlib
import webbrowser
import urllib.parse

from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, 
                             QPushButton, QListWidget, QLabel, QLineEdit, QSlider, QComboBox, 
                             QStyle, QListWidgetItem, QProgressBar, QFrame, QSplitter, QMenu, QInputDialog, QMessageBox, QFileDialog, QAbstractItemView)
from PyQt6.QtMultimedia import QMediaPlayer, QAudioOutput
from PyQt6.QtCore import QUrl, Qt, QSize, QTimer, QSettings
from PyQt6.QtGui import QPixmap, QKeySequence, QShortcut, QActionGroup

from src.ui.widgets import ClickableSlider, PreviewSaveDialog, LyricRowWidget, ProjectItemWidget, ProjectNameDialog, ToggleSwitch, ExtractionProgressWidget
from src.logic.threads import ExtractionThread
from src.utils.cache_manager import CacheManager, AUDIO_EXTENSIONS


# ==========================================
# 메인 에디터 창
# ==========================================
class LrcEditor(QMainWindow):
    """LRC 가사 에디터 메인 응용 프로그램"""
    
    def __init__(self):
        super().__init__()
        self.setWindowTitle("01_QuickLRC Pro - 가사 에디터")
        # 각 PC의 모니터 화면 크기에 맞게 초기 창 크기와 위치를 동적으로 설정
        screen = QApplication.primaryScreen().geometry()
        screen_width = screen.width()
        screen_height = screen.height()
        
        # 기본 크기는 모니터 해상도의 가로 80%, 세로 80%로 설정하되, 너무 크거나 작아지지 않도록 범위를 제한합니다.
        width = max(1024, min(int(screen_width * 0.8), 1400))
        height = max(768, min(int(screen_height * 0.8), 950))
        
        # 만약 모니터 해상도 자체가 최소 요구 해상도보다 작다면 화면 해상도에 직접 맞춤
        if screen_width < width:
            width = screen_width
        if screen_height < height:
            height = screen_height
            
        # 화면의 정중앙에 창을 배치
        x = (screen_width - width) // 2
        y = (screen_height - height) // 2
        
        self.setGeometry(x, y, width, height)
        self.setMinimumSize(860, 620)  # 노트북/고DPI 화면에서도 하단 플레이어가 잘리지 않도록 최소 크기 완화
        self.settings = QSettings("QuickLRC", "QuickLRCPro")
        
        # 캐시 및 데이터 관리자 초기화
        project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.cache_manager = CacheManager(project_root)
        
        # 추출 모델 및 언어 설정 상태 (UI 초기화 전 기본값 준비)
        self.selected_model = "large-v3"
        self.selected_language = "ko"

        # UI 초기화
        self._setup_ui()
        
        # 오디오 엔진 설정
        self._setup_audio()
        
        # 신호 및 전역 단축키 연결
        self._connect_signals()
        self._setup_shortcuts()
        
        # 데이터 초기화
        self.lyrics_data = []
        self.active_widget = None
        # 가사 검색 관련 변수
        self.search_results = []
        self.current_search_idx = -1
        self.current_search_widget = None

        # 실행 취소 / 다시 실행 스택
        self._undo_stack = []
        self._redo_stack = []
        self._max_undo = 50
        self._is_restoring_undo = False
        
        self.is_slider_dragging = False  # 슬라이더 드래그 상태
        
        # 현재 열린 비디오 정보
        self.current_video_id = None
        self.current_video_url = ""
        self.current_project_title = ""
        self.current_project_path = None
        self.is_extracting = False
        self._pre_extraction_video_id = None
        
        # 자동 저장 타이머
        self._autosave_timer = QTimer()
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.timeout.connect(self._autosave_lyrics)
        
        # 파일 드래그 앤 드롭 활성화
        self.setAcceptDrops(True)

        # 이전 사용자 설정 복원 (창 크기, 스플리터, 볼륨, 배속, 모델/언어 등)
        self._restore_user_settings()
        
        # 최근 작업 목록 로드
        self._load_recent_projects()
        self._load_home_view()

    def _setup_ui(self):
        """UI 구성"""
        # 다크 테마 및 슬림 스크롤바 적용 (10px 두께 확보 및 높은 대조비로 상시 가독성 극대화)
        self.setStyleSheet("""
            QMainWindow { background-color: #121212; color: #e0e0e0; }
            QScrollBar:vertical { border: none; background: #252526; width: 10px; margin: 0px; }
            QScrollBar::handle:vertical { background: #777777; min-height: 20px; border-radius: 5px; }
            QScrollBar::handle:vertical:hover { background: #007acc; }
            QScrollBar::handle:vertical:pressed { background: #005a9e; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
        """)

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ========================================
        # 최상단 전체 너비 공통 헤더바 (안 B: ☰ 좌측 최상단 고정)
        # ========================================
        self.top_bar_frame = QFrame()
        self.top_bar_frame.setStyleSheet(
            "QFrame { background-color: #18181b; border-bottom: 1px solid #2a2a2d; }"
        )
        top_layout = QHBoxLayout(self.top_bar_frame)
        top_layout.setContentsMargins(12, 8, 16, 8)
        top_layout.setSpacing(10)

        self.toggle_projects_btn = QPushButton("☰")
        self.toggle_projects_btn.setToolTip("프로젝트 목록 열기/닫기")
        self.toggle_projects_btn.setFixedSize(36, 36)
        self.toggle_projects_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_projects_btn.setStyleSheet(
            "QPushButton { background-color: transparent; color: #d4d4d8; border-radius: 6px; font-weight: bold; border: none; font-size: 16px; } "
            "QPushButton:hover { background-color: #2a2a2e; color: white; } "
            "QPushButton:pressed { background-color: #222226; }"
        )

        self.brand_label = QLabel("QuickLRC Pro")
        self.brand_label.setStyleSheet(
            "color: #f4f4f5; font-weight: bold; font-size: 14px; padding-right: 10px; border: none;"
        )

        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("유튜브 URL 입력 후 Enter...")
        self.url_input.setClearButtonEnabled(True)
        self.url_input.setFixedHeight(36)
        self.url_input.setStyleSheet(
            "QLineEdit { background-color: #242428; border: 1px solid #35353a; color: white; padding: 0 12px; border-radius: 6px; font-size: 13px; } "
            "QLineEdit:focus { border-color: #007acc; }"
        )

        # AI 모델 & 언어 설정 팝업 메뉴 버튼
        self.extract_options_btn = QPushButton("⚙ 한국어 · v3")
        self.extract_options_btn.setFixedHeight(36)
        self.extract_options_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.extract_options_btn.setStyleSheet(
            "QPushButton { background-color: #26262a; color: #bbb; border-radius: 6px; padding: 0 12px; border: 1px solid #35353a; font-size: 12px; } "
            "QPushButton:hover { background-color: #34343a; color: white; } "
            "QPushButton:disabled { color: #555; }"
        )
        self._setup_extract_options_menu()

        self.extract_btn = QPushButton("추출")
        self.extract_btn.setFixedHeight(36)
        self.extract_btn.setMinimumWidth(84)
        self.extract_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.extract_btn.setStyleSheet(
            "QPushButton { background-color: #007acc; color: white; border-radius: 6px; font-weight: bold; padding: 0 16px; border: none; font-size: 13px; } "
            "QPushButton:hover { background-color: #0090f0; } "
            "QPushButton:pressed { background-color: #005a9e; }"
        )

        top_layout.addWidget(self.toggle_projects_btn)
        top_layout.addWidget(self.brand_label)
        top_layout.addWidget(self.url_input, stretch=1)
        top_layout.addWidget(self.extract_options_btn)
        top_layout.addWidget(self.extract_btn)

        # 최상단 바 바로 아래 전체 너비 슬림 프로그레스 바
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(3)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setStyleSheet(
            "QProgressBar { border: none; background-color: #18181b; } QProgressBar::chunk { background-color: #007acc; }"
        )
        self.progress_bar.hide()

        main_layout.addWidget(self.top_bar_frame)
        main_layout.addWidget(self.progress_bar)

        # 스플리터로 사이드바와 메인 영역 분리
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter = self.splitter

        # 사이드바 (프로젝트 목록 - 최소 300px, 기본 340px 확보)
        self.project_list_container = QFrame()
        self.project_list_container.setMinimumWidth(300)
        self.project_list_container.setMaximumWidth(480)
        self.project_list_container.setStyleSheet("background-color: #18181a; border-right: 1px solid #2a2a2d;")
        project_area_layout = QVBoxLayout(self.project_list_container)
        project_area_layout.setContentsMargins(0, 0, 0, 0)
        project_area_layout.setSpacing(0)
        
        self.project_search_input = QLineEdit()
        self.project_search_input.setPlaceholderText("프로젝트 검색...")
        self.project_search_input.setClearButtonEnabled(True)
        self.project_search_input.setStyleSheet("background-color: #232326; border: none; border-bottom: 1px solid #2a2a2d; color: white; padding: 11px 12px; font-size: 13px;")
        
        self.project_list_widget = QListWidget()
        self.project_list_widget.setStyleSheet("""
            QListWidget { background-color: transparent; border: none; outline: none; padding: 8px; }
            QListWidget::item { padding: 0px; border-radius: 6px; color: #e0e0e0; font-weight: bold; }
            QListWidget::item:hover { background-color: #2c2c2c; }
            QListWidget::item:selected { background-color: #007acc; color: white; }
        """)

        project_area_layout.addWidget(self.project_search_input)
        project_area_layout.addWidget(self.project_list_widget)

        # 선택된 프로젝트 정보 (경로, 폴더 열기 버튼)
        self.project_info_container = QFrame()
        self.project_info_container.setStyleSheet("background-color: #252526; border-top: 1px solid #2a2a2a; padding: 10px;")
        project_info_layout = QVBoxLayout(self.project_info_container)
        
        path_label_title = QLabel("저장 위치:")
        path_label_title.setStyleSheet("font-weight: bold; color: #ccc; font-size: 11px;")
        
        self.project_path_label = QLabel("프로젝트를 선택하세요")
        self.project_path_label.setStyleSheet("color: #3498db; font-size: 10px;")
        self.project_path_label.setWordWrap(True)
        self.project_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.project_path_label.setOpenExternalLinks(True)
        
        self.project_link_label = QLabel("")
        self.project_link_label.setStyleSheet("color: #3498db; font-size: 10px;")
        self.project_link_label.setWordWrap(True)
        self.project_link_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.project_link_label.setOpenExternalLinks(True)
        
        project_info_layout.addWidget(path_label_title)
        project_info_layout.addWidget(self.project_path_label)
        project_info_layout.addWidget(self.project_link_label)
        
        project_area_layout.addWidget(self.project_info_container)
        self.project_info_container.hide()
        
        # 메인 콘텐츠 영역
        main_content_widget = QFrame()
        main_content_widget.setStyleSheet("background-color: #121212; border: none;")
        layout = QVBoxLayout(main_content_widget)
        layout.setContentsMargins(20, 14, 20, 18)
        layout.setSpacing(10)

        # 은은한 상태 표시줄
        self.status_label = QLabel("준비 완료")
        self.status_label.setStyleSheet("color: #7ea8cc; font-size: 12px; padding-left: 4px;")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        # ========================================
        # 가사 헤더 — 안 B (2단 분리: 1행 문서 타이틀 바 / 2행 편집 툴바)
        # ========================================
        mini_btn_style = """
            QPushButton { background-color: #2a2a2e; color: #ccc; border-radius: 5px; padding: 5px 10px; font-size: 12px; border: 1px solid #35353a; }
            QPushButton:hover { background-color: #38383d; color: white; }
            QPushButton:pressed { background-color: #222226; }
            QPushButton:disabled { background-color: #1f1f22; color: #555; border-color: #2a2a2d; }
        """

        # 1행: 문서 타이틀 바 (곡 제목 + 저장 상태 뱃지 + Undo/Redo + 내보내기)
        title_row_layout = QHBoxLayout()
        title_row_layout.setContentsMargins(4, 2, 4, 2)
        title_row_layout.setSpacing(8)

        self.lyric_title_label = QLabel("추출된 가사")
        self.lyric_title_label.setStyleSheet("color: #f0f0f0; font-weight: bold; font-size: 16px;")

        self.save_badge_label = QLabel("")
        self.save_badge_label.setStyleSheet("color: #777; font-size: 11px; padding-left: 4px;")

        self.undo_btn = QPushButton("↩")
        self.undo_btn.setToolTip("실행 취소 (Ctrl+Z)")
        self.undo_btn.setFixedSize(32, 30)
        self.undo_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.undo_btn.setStyleSheet(mini_btn_style)
        self.undo_btn.setEnabled(False)
        self.undo_btn.clicked.connect(self.undo_lyrics)

        self.redo_btn = QPushButton("↪")
        self.redo_btn.setToolTip("다시 실행 (Ctrl+Y)")
        self.redo_btn.setFixedSize(32, 30)
        self.redo_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.redo_btn.setStyleSheet(mini_btn_style)
        self.redo_btn.setEnabled(False)
        self.redo_btn.clicked.connect(self.redo_lyrics)

        self.preview_save_btn = QPushButton("내보내기")
        self.preview_save_btn.setToolTip("미리보기 · LRC/순수가사 복사 · 파일 저장 (자동저장 중 / 수동 저장: Ctrl+S)")
        self.preview_save_btn.setFixedHeight(30)
        self.preview_save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_save_btn.setStyleSheet(mini_btn_style)

        title_row_layout.addWidget(self.lyric_title_label)
        title_row_layout.addWidget(self.save_badge_label)
        title_row_layout.addStretch()
        title_row_layout.addWidget(self.undo_btn)
        title_row_layout.addWidget(self.redo_btn)
        title_row_layout.addWidget(self.preview_save_btn)

        # 2행: 편집 툴바 (검색 + 띄어쓰기 교정 + 자동 스크롤)
        toolbar_frame = QFrame()
        toolbar_frame.setStyleSheet("QFrame { background-color: #1a1a1d; border-radius: 8px; }")
        toolbar_layout = QHBoxLayout(toolbar_frame)
        toolbar_layout.setContentsMargins(8, 5, 8, 5)
        toolbar_layout.setSpacing(10)

        # 검색 컨테이너
        self.search_container = QWidget()
        self.search_container.setStyleSheet("background-color: #26262a; border: 1px solid #35353a; border-radius: 5px;")
        self.search_container.setFixedWidth(250)
        search_layout = QHBoxLayout(self.search_container)
        search_layout.setContentsMargins(6, 2, 4, 2)
        search_layout.setSpacing(4)

        self.lyric_search_input = QLineEdit()
        self.lyric_search_input.setPlaceholderText("가사 검색 (Ctrl+F)...")
        self.lyric_search_input.setStyleSheet("background-color: transparent; border: none; color: white; font-size: 12px;")
        self.lyric_search_input.returnPressed.connect(self._search_lyrics)
        self.lyric_search_input.setClearButtonEnabled(True)
        self.lyric_search_input.textChanged.connect(self._on_search_text_changed)
        
        self.search_btn = QPushButton("검색")
        self.search_btn.setFixedHeight(22)
        self.search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.search_btn.setStyleSheet("QPushButton { background-color: transparent; color: #aaa; border: none; font-size: 11px; padding: 0 4px; } QPushButton:hover { color: white; background-color: #38383d; border-radius: 3px; }")
        self.search_btn.clicked.connect(self._search_lyrics)
        
        self.search_count_label = QLabel("0/0")
        self.search_count_label.setStyleSheet("color: #777; font-size: 11px;")
        
        self.search_up_btn = QPushButton("▲")
        self.search_up_btn.setFixedSize(20, 20)
        self.search_up_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.search_up_btn.setStyleSheet("QPushButton { background: transparent; color: #999; border: none; font-size: 9px; } QPushButton:hover { color: white; }")
        self.search_up_btn.clicked.connect(self._search_prev)
        
        self.search_down_btn = QPushButton("▼")
        self.search_down_btn.setFixedSize(20, 20)
        self.search_down_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.search_down_btn.setStyleSheet("QPushButton { background: transparent; color: #999; border: none; font-size: 9px; } QPushButton:hover { color: white; }")
        self.search_down_btn.clicked.connect(self._search_next)
        
        search_layout.addWidget(self.lyric_search_input)
        search_layout.addWidget(self.search_btn)
        search_layout.addWidget(self.search_count_label)
        search_layout.addWidget(self.search_up_btn)
        search_layout.addWidget(self.search_down_btn)

        # 띄어쓰기 교정 토글
        self.spacing_toggle_container = QWidget()
        self.spacing_toggle_container.setStyleSheet("background: transparent;")
        spacing_layout = QHBoxLayout(self.spacing_toggle_container)
        spacing_layout.setContentsMargins(4, 0, 4, 0)
        spacing_layout.setSpacing(6)
        
        spacing_label = QLabel("띄어쓰기 교정")
        spacing_label.setStyleSheet("color: #aaa; font-size: 12px;")
        
        self.spacing_switch = ToggleSwitch()
        self.spacing_switch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.spacing_switch.toggled.connect(self._toggle_spacing_check)
        
        spacing_layout.addWidget(spacing_label)
        spacing_layout.addWidget(self.spacing_switch)

        self.auto_scroll_btn = QPushButton("자동 스크롤 켬")
        self.auto_scroll_btn.setCheckable(True)
        self.auto_scroll_btn.setChecked(True)
        self.auto_scroll_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.auto_scroll_btn.setStyleSheet("QPushButton { background-color: #2a2a2e; color: #aaa; border-radius: 5px; padding: 4px 10px; font-size: 12px; border: 1px solid #35353a; } QPushButton:hover { color: white; }")
        self.auto_scroll_btn.clicked.connect(self._toggle_auto_scroll)

        toolbar_layout.addWidget(self.search_container)
        toolbar_layout.addStretch()
        toolbar_layout.addWidget(self.spacing_toggle_container)
        toolbar_layout.addWidget(self.auto_scroll_btn)
        
        # 가사 영역 컨테이너
        self.lyric_container = QWidget()
        lyric_container_layout = QVBoxLayout(self.lyric_container)
        lyric_container_layout.setContentsMargins(0, 0, 0, 0)
        lyric_container_layout.setSpacing(6)
        lyric_container_layout.addLayout(title_row_layout)
        lyric_container_layout.addWidget(toolbar_frame)

        # 가사 리스트 영역
        self.lyric_list = QListWidget()
        self.lyric_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn) # [UX 패치] 세로 스크롤바 상시 표시 강제 지정 (평소에도 즉시 보이도록)
        self.lyric_list.setStyleSheet("""
            QListWidget { background-color: #1e1e1e; border: none; border-radius: 12px; outline: none; padding: 5px; } 
            QListWidget::item { color: transparent !important; background: transparent; } 
            QListWidget::item:hover { background: transparent; }
            QListWidget::item:selected { background: transparent; }
        """)
        lyric_container_layout.addWidget(self.lyric_list)
        layout.addWidget(self.lyric_container)
        
        # [NEW] 가운데 정렬된 세련된 홈 가이드 패널 위젯
        self.home_guide_widget = QFrame()
        self.home_guide_widget.setStyleSheet("QFrame { background-color: #1e1e1e; border-radius: 12px; border: none; }")
        guide_layout = QVBoxLayout(self.home_guide_widget)
        guide_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        guide_layout.setSpacing(15)
        
        guide_icon = QLabel("🎵")
        guide_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        guide_icon.setStyleSheet("font-size: 48px; color: #007acc; margin-bottom: 5px;")
        
        guide_title = QLabel("QuickLRC Pro")
        guide_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        guide_title.setStyleSheet("font-size: 22px; font-weight: bold; color: white;")
        
        guide_desc = QLabel(
            "유튜브 동영상 링크를 상단에 입력하고 <b>추출</b> 버튼을 눌러주세요.<br>"
            "또는 <b>로컬 파일 선택</b> 버튼으로 PC의 음원 파일을 직접 가사로 추출할 수 있습니다.<br><br>"
            "왼쪽 프로젝트 목록(☰)에서 이전 작업을 바로 불러올 수 있습니다."
        )
        guide_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        guide_desc.setWordWrap(True)
        guide_desc.setStyleSheet("font-size: 14px; color: #888; line-height: 1.6;")
        
        # 가사 저장 폴더 열기 / 로컬 파일 선택 가로 레이아웃
        btn_row_layout = QHBoxLayout()
        btn_row_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        btn_row_layout.setSpacing(15)

        # 로컬 파일 선택 버튼 (홈 카드 중앙 배치 - 사용자 피드백 반영)
        self.home_file_btn = QPushButton("🎵 로컬 파일 선택")
        self.home_file_btn.setFixedWidth(160)
        self.home_file_btn.setFixedHeight(38)
        self.home_file_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.home_file_btn.setStyleSheet("""
            QPushButton { background-color: #007acc; color: white; border: none; border-radius: 6px; font-weight: bold; font-size: 12px; } 
            QPushButton:hover { background-color: #0098ff; } 
            QPushButton:pressed { background-color: #005a9e; }
        """)
        self.home_file_btn.clicked.connect(self._open_local_file)

        # 가사 폴더 열기 버튼
        self.home_folder_btn = QPushButton("📂 가사 폴더 열기")
        self.home_folder_btn.setFixedWidth(160)
        self.home_folder_btn.setFixedHeight(38)
        self.home_folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.home_folder_btn.setStyleSheet("""
            QPushButton { background-color: #2d2d2d; color: #007acc; border: 1px solid #3d3d3d; border-radius: 6px; font-weight: bold; font-size: 12px; } 
            QPushButton:hover { background-color: #3e3e42; color: #0098ff; } 
            QPushButton:pressed { background-color: #2e2e32; }
        """)
        self.home_folder_btn.clicked.connect(self._open_cache_folder)

        btn_row_layout.addWidget(self.home_file_btn)
        btn_row_layout.addWidget(self.home_folder_btn)

        guide_layout.addStretch()
        guide_layout.addWidget(guide_icon)
        guide_layout.addWidget(guide_title)
        guide_layout.addWidget(guide_desc)
        guide_layout.addLayout(btn_row_layout)
        guide_layout.addStretch()
        
        layout.addWidget(self.home_guide_widget)

        # 플레이어 영역
        player_container = QFrame()
        player_container.setStyleSheet("background-color: #1e1e1e; border-radius: 12px; padding: 15px;")
        player_vbox = QVBoxLayout(player_container)
        
        # 탐색 슬라이더 (안정적인 기본 다크 스타일로 롤백하여 렌더러 프리징 해결)
        self.seek_slider = ClickableSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setStyleSheet("""
            QSlider::groove:horizontal { 
                background: #333; 
                height: 6px; 
                border-radius: 3px;
            } 
            QSlider::sub-page:horizontal {
                background: #007acc;
                height: 6px; 
                border-radius: 3px;
            }
            QSlider::handle:horizontal { 
                background: #007acc; 
                width: 14px; 
                height: 14px; 
                margin: -4px 0; 
                border-radius: 7px; 
            }
            QSlider::handle:horizontal:hover {
                background: #0098ff;
            }
        """)
        player_vbox.addWidget(self.seek_slider)

        # 하단 컨트롤 바
        ctrl_layout = QHBoxLayout()
        ctrl_layout.setContentsMargins(0, 5, 0, 0)

        self.time_label = QLabel("00:00.00 / 00:00.00")
        self.time_label.setStyleSheet("font-family: 'Consolas'; color: #888; font-size: 13px;")
        
        seek_step_style = "QPushButton { background-color: #2d2d2d; color: #ddd; border-radius: 18px; border: none; font-size: 13px; font-weight: bold; } QPushButton:hover { background-color: #3e3e42; color: white; } QPushButton:pressed { background-color: #252526; }"
        self.seek_back_btn = QPushButton("⏪")
        self.seek_back_btn.setToolTip("5초 뒤로 (← / Alt+←)")
        self.seek_back_btn.setFixedSize(36, 36)
        self.seek_back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.seek_back_btn.setStyleSheet(seek_step_style)

        self.play_btn = QPushButton()
        self.play_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
        self.play_btn.setToolTip("재생 / 일시정지 (Space / Ctrl+Space)")
        self.play_btn.setFixedSize(50, 50)
        self.play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_btn.setStyleSheet("QPushButton { background-color: #007acc; border-radius: 25px; border: none; } QPushButton:hover { background-color: #0098ff; } QPushButton:pressed { background-color: #005a9e; }")

        self.seek_fwd_btn = QPushButton("⏩")
        self.seek_fwd_btn.setToolTip("5초 앞으로 (→ / Alt+→)")
        self.seek_fwd_btn.setFixedSize(36, 36)
        self.seek_fwd_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.seek_fwd_btn.setStyleSheet(seek_step_style)
        
        # 배속 선택
        self.speed_combo = QComboBox()
        self.speed_combo.addItems(["0.50x", "0.75x", "1.00x", "1.25x", "1.50x", "2.00x"])
        self.speed_combo.setCurrentText("1.00x")
        self.speed_combo.setFixedWidth(70)
        self.speed_combo.setFixedHeight(34)
        self.speed_combo.setStyleSheet("""
            QComboBox { background-color: #3e3e42; color: white; border-radius: 6px; padding: 0 5px; border: none; font-weight: bold; font-size: 11px; text-align: center; }
            QComboBox::drop-down { border: none; width: 0px; }
        """)

        # 볼륨 섹션
        vol_layout = QHBoxLayout()
        vol_layout.setSpacing(1)
        self.vol_icon = QLabel()
        self.vol_icon.setPixmap(self.style().standardPixmap(QStyle.StandardPixmap.SP_MediaVolume))
        self.vol_icon.setFixedSize(30, 30)
        self.vol_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(50)
        self.volume_slider.setFixedWidth(90)
        self.volume_slider.setStyleSheet("""
            QSlider::groove:horizontal { background: #333; height: 4px; } 
            QSlider::handle:horizontal { background: #aaa; width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; }
        """)
        vol_layout.addWidget(self.vol_icon)
        vol_layout.addWidget(self.volume_slider)

        ctrl_layout.addWidget(self.time_label)
        ctrl_layout.addStretch()
        ctrl_layout.addWidget(self.seek_back_btn)
        ctrl_layout.addSpacing(8)
        ctrl_layout.addWidget(self.play_btn)
        ctrl_layout.addSpacing(8)
        ctrl_layout.addWidget(self.seek_fwd_btn)
        ctrl_layout.addStretch()
        ctrl_layout.addWidget(self.speed_combo)
        ctrl_layout.addLayout(vol_layout)
        player_vbox.addLayout(ctrl_layout)
        
        layout.addWidget(player_container)
        
        # 스플리터에 위젯들 추가 (사이드바 기본 340px 확보)
        splitter.addWidget(self.project_list_container)
        splitter.addWidget(main_content_widget)
        splitter.setSizes([340, 960])

        main_layout.addWidget(splitter, stretch=1)

    def _setup_extract_options_menu(self):
        """상단바 ⚙ 옵션 버튼의 AI 모델/언어 선택 팝업 메뉴 구성"""
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu { background-color: #232326; color: #e0e0e0; border: 1px solid #3a3a40; padding: 4px; }
            QMenu::item { padding: 6px 20px 6px 26px; border-radius: 4px; }
            QMenu::item:selected { background-color: #007acc; color: white; }
            QMenu::separator { height: 1px; background: #35353a; margin: 4px 8px; }
        """)

        model_header = menu.addAction("AI 모델")
        model_header.setEnabled(False)
        self._model_action_group = QActionGroup(self)
        self._model_action_group.setExclusive(True)
        self._model_actions = {}
        for code, label in (
            ("large-v3", "고품질 (large-v3 · 최고 정확도/고사양)"),
            ("medium", "균형 (medium · 일반 PC 추천)"),
            ("small", "빠름 (small · 저사양/빠른 추출)"),
        ):
            act = menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(code == "large-v3")
            act.triggered.connect(lambda checked, c=code: self._set_selected_model(c))
            self._model_action_group.addAction(act)
            self._model_actions[code] = act

        menu.addSeparator()

        lang_header = menu.addAction("전사 언어")
        lang_header.setEnabled(False)
        self._lang_action_group = QActionGroup(self)
        self._lang_action_group.setExclusive(True)
        self._lang_actions = {}
        for code, label in (("ko", "한국어"), ("auto", "자동 감지"), ("en", "영어"), ("ja", "일본어")):
            act = menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(code == "ko")
            act.triggered.connect(lambda checked, c=code: self._set_selected_language(c))
            self._lang_action_group.addAction(act)
            self._lang_actions[code] = act

        self.extract_options_menu = menu
        self.extract_options_btn.setMenu(menu)
        self._update_extract_options_label()

    def _set_selected_model(self, model_code):
        if model_code in self._model_actions:
            self.selected_model = model_code
            self._model_actions[model_code].setChecked(True)
            self._update_extract_options_label()

    def _set_selected_language(self, lang_code):
        if lang_code in self._lang_actions:
            self.selected_language = lang_code
            self._lang_actions[lang_code].setChecked(True)
            self._update_extract_options_label()

    def _update_extract_options_label(self):
        model_short = {"large-v3": "v3", "medium": "med", "small": "sml"}.get(self.selected_model, self.selected_model)
        lang_label = {"ko": "한국어", "auto": "자동", "en": "영어", "ja": "일본어"}.get(self.selected_language, self.selected_language)
        self.extract_options_btn.setText(f"⚙ {lang_label} · {model_short}")
        self.extract_options_btn.setToolTip(f"추출 옵션 (모델: {self.selected_model} / 언어: {lang_label})")

    @staticmethod
    def _slider_to_audio_volume(slider_val):
        """슬라이더(0~100)를 청감 곡선으로 변환 (중앙 50 = 편안한 0.15, 최대 100 = 0.60)"""
        norm = max(0.0, min(1.0, slider_val / 100.0))
        return (norm ** 2) * 0.60
    
    def _setup_audio(self):
        """오디오 재생기 설정"""
        self.player = QMediaPlayer()
        self.audio_output = QAudioOutput()
        self.player.setAudioOutput(self.audio_output)
        self.audio_output.setVolume(self._slider_to_audio_volume(50))

    def _connect_signals(self):
        """모든 신호 연결"""
        # 플레이어 신호
        self.player.positionChanged.connect(self.update_time)
        self.player.durationChanged.connect(self._on_duration_changed)
        self.player.playbackStateChanged.connect(self._on_playback_state_changed)
        self.player.errorOccurred.connect(self._on_player_error)
        
        # 재생바 신호 (사용자가 드래그할 때)
        self.seek_slider.sliderPressed.connect(self._on_slider_pressed)
        self.seek_slider.sliderReleased.connect(self._on_slider_released)
        self.seek_slider.sliderMoved.connect(self._on_slider_moved)
        
        # 버튼 신호
        self.extract_btn.clicked.connect(self._on_extract_btn_clicked)
        self.preview_save_btn.clicked.connect(self.show_preview)
        self.seek_back_btn.clicked.connect(lambda: self.seek_relative(-5000))
        self.play_btn.clicked.connect(self.toggle_play)
        self.seek_fwd_btn.clicked.connect(lambda: self.seek_relative(5000))
        self.toggle_projects_btn.clicked.connect(self.toggle_project_list_visibility)
        
        # 배속 및 음량 신호 (청감 곡선 적용)
        self.speed_combo.currentTextChanged.connect(lambda t: self.player.setPlaybackRate(float(t.replace("x",""))))
        self.volume_slider.valueChanged.connect(lambda v: self.audio_output.setVolume(self._slider_to_audio_volume(v)))

        # 프로젝트 목록 신호
        self.project_list_widget.itemClicked.connect(self._on_project_selected)
        self.project_search_input.textChanged.connect(self._filter_projects)
        self.url_input.textChanged.connect(self._on_url_text_changed)
        self.url_input.returnPressed.connect(self._on_url_return_pressed)
        
        # 가사 리스트 클릭 신호
        self.lyric_list.itemClicked.connect(self._on_lyric_item_clicked)
        
        # 가사 리스트 수동 스크롤 감지
        self.lyric_list.verticalScrollBar().valueChanged.connect(self._on_scroll_value_changed)
        
        # 자동 스크롤 추적 플래그
        self._is_programmatic_scroll = False

    def _setup_shortcuts(self):
        """텍스트 편집 중에도 충돌 없이 동작하는 전역 단축키 설정"""
        self._sc_play = QShortcut(QKeySequence("Ctrl+Space"), self)
        self._sc_play.activated.connect(self.toggle_play)

        self._sc_seek_back = QShortcut(QKeySequence("Alt+Left"), self)
        self._sc_seek_back.activated.connect(lambda: self.seek_relative(-5000))

        self._sc_seek_fwd = QShortcut(QKeySequence("Alt+Right"), self)
        self._sc_seek_fwd.activated.connect(lambda: self.seek_relative(5000))

        self._sc_save = QShortcut(QKeySequence("Ctrl+S"), self)
        self._sc_save.activated.connect(self.save_project)

        self._sc_find = QShortcut(QKeySequence("Ctrl+F"), self)
        self._sc_find.activated.connect(self._focus_lyric_search)

        self._sc_undo = QShortcut(QKeySequence("Ctrl+Z"), self)
        self._sc_undo.activated.connect(self._handle_undo_shortcut)

        self._sc_redo = QShortcut(QKeySequence("Ctrl+Y"), self)
        self._sc_redo.activated.connect(self._handle_redo_shortcut)

        self._sc_redo_alt = QShortcut(QKeySequence("Ctrl+Shift+Z"), self)
        self._sc_redo_alt.activated.connect(self._handle_redo_shortcut)

    def _restore_user_settings(self):
        """이전 종료 시 저장된 창 크기, 볼륨, 배속, 모델/언어, 띄어쓰기 토글 복원"""
        geom = self.settings.value("geometry")
        if geom:
            self.restoreGeometry(geom)

        splitter_sizes = self.settings.value("splitter_sizes")
        if splitter_sizes and isinstance(splitter_sizes, list) and len(splitter_sizes) == 2:
            try:
                left_w = max(300, min(480, int(splitter_sizes[0])))
                right_w = max(560, int(splitter_sizes[1]))
                self.splitter.setSizes([left_w, right_w])
            except (ValueError, TypeError):
                pass

        vol = self.settings.value("volume_v2", 50, type=int)
        vol = max(0, min(100, vol))
        self.volume_slider.setValue(vol)
        self.audio_output.setVolume(self._slider_to_audio_volume(vol))

        speed = self.settings.value("speed", "1.00x", type=str)
        if self.speed_combo.findText(speed) != -1:
            self.speed_combo.setCurrentText(speed)

        spacing_on = self.settings.value("spacing_check", False, type=bool)
        if spacing_on:
            self.spacing_switch.setChecked(True)
            self.spacing_switch._position = 1

        saved_model = self.settings.value("whisper_model", "large-v3", type=str)
        self._set_selected_model(saved_model)

        saved_lang = self.settings.value("whisper_lang", "ko", type=str)
        self._set_selected_language(saved_lang)

    def _save_user_settings(self):
        """현재 사용자 환경 설정 저장"""
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("splitter_sizes", self.splitter.sizes())
        self.settings.setValue("volume_v2", self.volume_slider.value())
        self.settings.setValue("speed", self.speed_combo.currentText())
        self.settings.setValue("spacing_check", self.spacing_switch.isChecked())
        self.settings.setValue("whisper_model", self._get_selected_model())
        self.settings.setValue("whisper_lang", self._get_selected_language())

    def _get_selected_model(self):
        return self.selected_model or "large-v3"

    def _get_selected_language(self):
        return self.selected_language or "ko"

    def _focus_lyric_search(self):
        """Ctrl+F: 가사 검색창으로 즉시 포커스"""
        if self.lyric_container.isVisible():
            self.lyric_search_input.setFocus()
            self.lyric_search_input.selectAll()

    def _on_url_return_pressed(self):
        """URL 입력창에서 Enter 시 가사 추출 시작"""
        if not getattr(self, "is_extracting", False):
            self.start_extraction_info_fetch()

    def seek_relative(self, delta_ms):
        """현재 재생 위치에서 delta_ms만큼 앞/뒤로 이동"""
        if self.player.source().isEmpty():
            return
        duration = self.player.duration()
        target = self.player.position() + delta_ms
        if duration > 0:
            target = max(0, min(duration, target))
        else:
            target = max(0, target)
        self.player.setPosition(target)

    def _on_scroll_value_changed(self, value):
        """사용자가 수동으로 스크롤하면 자동 스크롤을 해제합니다."""
        if hasattr(self, '_is_programmatic_scroll') and self._is_programmatic_scroll:
            return
            
        if hasattr(self, 'auto_scroll_btn') and self.auto_scroll_btn.isChecked():
            self.auto_scroll_btn.setChecked(False)
            self._update_auto_scroll_ui()

    def _toggle_auto_scroll(self):
        """자동 스크롤 버튼 클릭 처리"""
        self._update_auto_scroll_ui()
        if self.auto_scroll_btn.isChecked():
            if self.active_widget and hasattr(self.active_widget, 'item'):
                self._is_programmatic_scroll = True
                self.lyric_list.scrollToItem(self.active_widget.item, QAbstractItemView.ScrollHint.PositionAtCenter)
                self._is_programmatic_scroll = False

    def _update_auto_scroll_ui(self):
        if self.auto_scroll_btn.isChecked():
            self.auto_scroll_btn.setText("자동 스크롤 켬")
            self.auto_scroll_btn.setStyleSheet("QPushButton { background-color: #2a2a2e; color: #aaa; border-radius: 5px; padding: 4px 10px; font-size: 12px; border: 1px solid #35353a; } QPushButton:hover { color: white; }")
        else:
            self.auto_scroll_btn.setText("자동 스크롤 복귀")
            self.auto_scroll_btn.setStyleSheet("QPushButton { background-color: #007acc; color: white; border-radius: 5px; padding: 4px 10px; font-size: 12px; font-weight: bold; border: none; } QPushButton:hover { background-color: #0090f0; }")

    # ========================================
    # 가사 리스트 관리
    # ========================================
    def add_lyric_item(self, text, index=None):
        """가사 아이템 추가"""
        item = QListWidgetItem()
        item.setText(text)
        if index is not None:
            self.lyric_list.insertItem(index, item)
        else:
            self.lyric_list.addItem(item)
        
        is_first = (self.lyric_list.row(item) == 0)
        row_widget = LyricRowWidget(text, item, self, is_first)
        if hasattr(self, "spacing_switch") and self.spacing_switch.isChecked():
            row_widget.set_spacing_check_enabled(True)
        item.setSizeHint(QSize(0, 50))
        self.lyric_list.setItemWidget(item, row_widget)

    def remove_line(self, item):
        """가사 줄 삭제 (Undo 지원)"""
        self._push_undo_state()
        self.lyric_list.takeItem(self.lyric_list.row(item))
        self.refresh_all_widgets()
        self._trigger_autosave()
        self.status_label.setText("🗑️ 가사 줄이 삭제되었습니다. (Ctrl+Z로 되돌리기 가능)")

    def _clear_undo_history(self):
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._update_undo_redo_ui()

    def _update_undo_redo_ui(self):
        if hasattr(self, "undo_btn"):
            self.undo_btn.setEnabled(bool(self._undo_stack))
        if hasattr(self, "redo_btn"):
            self.redo_btn.setEnabled(bool(self._redo_stack))

    def _get_current_lyrics_snapshot(self):
        return [self.lyric_list.item(i).text() for i in range(self.lyric_list.count())]

    def _push_undo_state(self):
        if getattr(self, "_is_restoring_undo", False) or getattr(self, "is_extracting", False):
            return
        snapshot = self._get_current_lyrics_snapshot()
        if self._undo_stack and self._undo_stack[-1] == snapshot:
            return
        self._undo_stack.append(snapshot)
        if len(self._undo_stack) > self._max_undo:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._update_undo_redo_ui()

    def _apply_lyrics_snapshot(self, lines):
        self._is_restoring_undo = True
        try:
            scroll_pos = self.lyric_list.verticalScrollBar().value()
            self._clear_search_highlight()
            self.search_results = []
            self.current_search_idx = -1
            self.search_count_label.setText("0/0")

            self.active_widget = None
            self.lyric_list.blockSignals(True)
            self.lyric_list.clear()
            for line in lines:
                self.add_lyric_item(line)
            self.lyric_list.blockSignals(False)
            self.update_lyrics_sync_data()
            self.lyric_list.verticalScrollBar().setValue(scroll_pos)
            self._trigger_autosave()
        finally:
            self._is_restoring_undo = False

    def _handle_undo_shortcut(self):
        focused = QApplication.focusWidget()
        if isinstance(focused, QLineEdit) and focused.isUndoAvailable():
            focused.undo()
            return
        self.undo_lyrics()

    def _handle_redo_shortcut(self):
        focused = QApplication.focusWidget()
        if isinstance(focused, QLineEdit) and focused.isRedoAvailable():
            focused.redo()
            return
        self.redo_lyrics()

    def undo_lyrics(self):
        """가사 리스트 변경 실행 취소"""
        if not self._undo_stack or self.is_extracting:
            return
        self._redo_stack.append(self._get_current_lyrics_snapshot())
        prev_lines = self._undo_stack.pop()
        self._apply_lyrics_snapshot(prev_lines)
        self._update_undo_redo_ui()
        self.status_label.setText("↩️ 이전 상태로 되돌렸습니다.")

    def redo_lyrics(self):
        """가사 리스트 변경 다시 실행"""
        if not self._redo_stack or self.is_extracting:
            return
        self._undo_stack.append(self._get_current_lyrics_snapshot())
        next_lines = self._redo_stack.pop()
        self._apply_lyrics_snapshot(next_lines)
        self._update_undo_redo_ui()
        self.status_label.setText("↪ 다시 실행했습니다.")

    def focus_adjacent_lyric_row(self, current_item, delta, col="lyric"):
        """키보드 ↑/↓/Enter로 위/아래 가사 줄 입력창으로 포커스 이동"""
        row = self.lyric_list.row(current_item)
        if row == -1:
            return
        target_row = row + delta
        if not (0 <= target_row < self.lyric_list.count()):
            return
        target_item = self.lyric_list.item(target_row)
        target_widget = self.lyric_list.itemWidget(target_item)
        if not target_widget or getattr(target_widget, "is_guide", False):
            return
        self._is_programmatic_scroll = True
        self.lyric_list.scrollToItem(target_item, QAbstractItemView.ScrollHint.EnsureVisible)
        self._is_programmatic_scroll = False
        self.lyric_list.setCurrentItem(target_item)
        target_input = target_widget.ts_input if col == "ts" else target_widget.lyric_input
        target_input.setFocus()
        target_input.setCursorPosition(len(target_input.text()))

    def insert_new_line(self, target_item=None, above=False):
        """새로운 가사 줄 추가 (사용자 지정 1, 2번 규칙 정밀 반영 + 새 줄 자동 포커스)"""
        self._sync_focused_lyric_row(allow_sort=False)
        self._push_undo_state()

        if target_item:
            row = self.lyric_list.row(target_item)
        else:
            row = self.lyric_list.currentRow()
            
        if row == -1: 
            if self.lyric_list.count() > 0:
                row = self.lyric_list.count() - 1
            else:
                self.add_lyric_item("[00:00.00] ")
                self.sort_lyrics_by_time()
                self._focus_row_input(0)
                self._trigger_autosave()
                return

        # 시간 파싱 헬퍼 함수
        def parse_to_ms(text_str):
            m = re.search(r'\[(\d{2}):(\d{2})\.(\d{2,3})\]', text_str)
            if m:
                min_part, sec_part, ms_part = int(m.group(1)), int(m.group(2)), m.group(3)
                ms_val = int(ms_part) * 10 if len(ms_part) == 2 else int(ms_part)
                return (min_part * 60 + sec_part) * 1000 + ms_val
            return None

        idx = row if above else row + 1
        
        # 이전 행과 다음 행의 시간 추출
        prev_time = None
        next_time = None
        
        if idx > 0 and idx - 1 < self.lyric_list.count():
            prev_time = parse_to_ms(self.lyric_list.item(idx - 1).text())
        if idx < self.lyric_list.count():
            next_time = parse_to_ms(self.lyric_list.item(idx).text())
            
        # 플레이어 재생 시각 추출
        has_audio = not self.player.source().isEmpty()
        current_pos = self.player.position()
        
        target_ms = 0
        
        # [규칙 1 & 2 지능형 시간 판별 로직]
        if prev_time is not None and next_time is not None:
            if has_audio and prev_time <= current_pos <= next_time:
                target_ms = current_pos
            else:
                if above:
                    if next_time - 1000 >= prev_time:
                        target_ms = next_time - 1000
                    else:
                        target_ms = (prev_time + next_time) // 2
                else:
                    if prev_time + 1000 <= next_time:
                        target_ms = prev_time + 1000
                    else:
                        target_ms = (prev_time + next_time) // 2
                        
        elif prev_time is not None:
            if has_audio and current_pos >= prev_time:
                target_ms = current_pos
            else:
                target_ms = prev_time + 1000
                
        elif next_time is not None:
            if has_audio and current_pos <= next_time:
                target_ms = current_pos
            else:
                target_ms = max(0, next_time - 1000)
                
        else:
            target_ms = max(0, current_pos) if has_audio else 0

        new_ts = f"[{self.format_time(target_ms)}]"
        new_line_text = f"{new_ts} "

        self.add_lyric_item(new_line_text, index=idx)
        self.sort_lyrics_by_time()

        # 방금 추가된 빈 줄로 자동 스크롤 및 포커스 이동
        focus_idx = idx
        if not (0 <= focus_idx < self.lyric_list.count() and self.lyric_list.item(focus_idx).text() == new_line_text):
            for i in range(self.lyric_list.count()):
                if self.lyric_list.item(i).text() == new_line_text:
                    focus_idx = i
                    break
        self._focus_row_input(focus_idx)
        self._trigger_autosave()

    def _focus_row_input(self, row_idx):
        if 0 <= row_idx < self.lyric_list.count():
            item = self.lyric_list.item(row_idx)
            self._is_programmatic_scroll = True
            self.lyric_list.scrollToItem(item, QAbstractItemView.ScrollHint.PositionAtCenter)
            self._is_programmatic_scroll = False
            self.lyric_list.setCurrentItem(item)
            widget = self.lyric_list.itemWidget(item)
            if widget and hasattr(widget, "lyric_input"):
                widget.lyric_input.setFocus()

    def refresh_all_widgets(self):
        """모든 위젯 새로고침"""
        self.active_widget = None
        scroll_pos = self.lyric_list.verticalScrollBar().value()
        texts = [self.lyric_list.item(i).text() for i in range(self.lyric_list.count())]
        self.lyric_list.clear()
        for t in texts:
            self.add_lyric_item(t)
        self.update_lyrics_sync_data()
        self.lyric_list.verticalScrollBar().setValue(scroll_pos)

    # ========================================
    # 추출 기능 플로우
    # ========================================
    def _extract_candidate_video_id(self, cleaned_url):
        """네트워크 조회 전에 URL 또는 로컬 경로에서 즉시 video_id 후보 추출"""
        if not cleaned_url:
            return None
        if os.path.isfile(cleaned_url):
            norm_local = os.path.normcase(os.path.normpath(os.path.abspath(cleaned_url)))
            return hashlib.md5(norm_local.encode("utf-8")).hexdigest()[:11]
        try:
            parsed = urllib.parse.urlparse(cleaned_url)
            q = urllib.parse.parse_qs(parsed.query)
            if "v" in q and q["v"]:
                return q["v"][0]
        except Exception:
            pass
        return None

    def _prompt_duplicate_project(self, existing_project):
        """중복 프로젝트 처리 선택 다이얼로그 표시"""
        msg_box = QMessageBox(self)
        msg_box.setWindowTitle("프로젝트 중복 알림")
        msg_box.setText(f"이미 '{existing_project['display_title']}' 작업 내역이 존재합니다.\n어떻게 진행하시겠습니까?")

        load_btn = msg_box.addButton("기존 곡 열기", QMessageBox.ButtonRole.AcceptRole)
        reextract_btn = msg_box.addButton("덮어쓰고 다시 추출", QMessageBox.ButtonRole.ActionRole)
        newsession_btn = msg_box.addButton("새 프로젝트로 추출", QMessageBox.ButtonRole.ActionRole)
        msg_box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        msg_box.setDefaultButton(load_btn)

        msg_box.exec()
        clicked = msg_box.clickedButton()
        if clicked == load_btn:
            return "load"
        if clicked == reextract_btn:
            return "overwrite"
        if clicked == newsession_btn:
            return "new_session"
        return "cancel"

    def _set_extraction_ui_locked(self, locked):
        """추출 중 UI 잠금/해제 공통 제어"""
        self.preview_save_btn.setEnabled(not locked)
        self.extract_options_btn.setEnabled(not locked)
        self.toggle_projects_btn.setEnabled(not locked)
        self.url_input.setEnabled(not locked)
        self.lyric_list.setEnabled(not locked)
        self.project_list_widget.setEnabled(not locked)
        self.project_search_input.setEnabled(not locked)

    def _start_actual_extraction(self, url, display_title, thumbnail_url="", is_force_extract=False, target_custom_id=None, show_pending=True):
        """실제 오디오 다운로드 및 Whisper 가사 추출 스레드 시작"""
        if hasattr(self, 'home_guide_widget'):
            self.home_guide_widget.hide()
            if hasattr(self, 'lyric_container'): self.lyric_container.show()
            else: self.lyric_list.show()

        self.is_extracting = True
        self.extract_btn.setText("취소")
        self.extract_btn.setStyleSheet("QPushButton { background-color: #c0392b; color: white; border-radius: 6px; font-weight: bold; padding: 0 16px; border: none; font-size: 13px; } QPushButton:hover { background-color: #e74c3c; } QPushButton:pressed { background-color: #a93226; }")
        self.extract_btn.setEnabled(True)
        self._set_extraction_ui_locked(True)

        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()

        self.lyric_list.clear()
        progress_item = QListWidgetItem()
        progress_item.setFlags(Qt.ItemFlag.NoItemFlags)
        progress_item.setSizeHint(QSize(0, 500))
        self.lyric_list.addItem(progress_item)

        self.extraction_progress_widget = ExtractionProgressWidget()
        self.lyric_list.setItemWidget(progress_item, self.extraction_progress_widget)
        self.extraction_progress_widget.set_status("⏳ 추출 준비 중...")
        self.extraction_progress_widget.set_progress(0)

        self.player.setSource(QUrl())
        self.seek_slider.setRange(0, 0)
        self.seek_slider.setValue(0)
        self.time_label.setText("00:00.00 / 00:00.00")
        self.status_label.setText("⏳ 추출 준비 중...")

        if show_pending:
            self._pending_extraction_name = display_title
            self._pending_thumbnail_url = thumbnail_url
            self._add_pending_project_item(display_title, thumbnail_url)

        self.extraction_thread = ExtractionThread(
            url,
            display_title=display_title,
            thumbnail_url=thumbnail_url,
            force_extract=is_force_extract,
            custom_id=target_custom_id,
            model_size=self._get_selected_model(),
            language=self._get_selected_language(),
        )
        self.extraction_thread.status_signal.connect(self.update_status)
        self.extraction_thread.progress_signal.connect(self.update_progress)
        self.extraction_thread.finished_signal.connect(self.on_extraction_finished)
        self.extraction_thread.error_signal.connect(self.on_extraction_error)
        self.extraction_thread.start()

    def start_extraction_info_fetch(self):
        """1단계: 즉시 캐시 중복 검사 후, 신규 곡일 때만 영상 정보 조회"""
        url = self.url_input.text().strip()
        if not url or url == "recovered_local_folder":
            return

        # 추출 시작 전 편집 중인 가사 즉시 저장 및 이전 프로젝트 기억 (취소/오류 시 복귀용)
        self._flush_pending_autosave()
        self._pre_extraction_video_id = self.current_video_id

        cleaned_url = self._clean_youtube_url(url)
        self.url_input.setText(cleaned_url)

        # 네트워크 대기 없이 캐시 중복 즉시 확인
        candidate_vid = self._extract_candidate_video_id(cleaned_url)
        existing_project = self.cache_manager.check_duplicate(cleaned_url, video_id=candidate_vid)
        if existing_project:
            action = self._prompt_duplicate_project(existing_project)
            if action == "load":
                self._load_project_by_id(existing_project["video_id"])
                return
            elif action == "overwrite":
                thumb = existing_project.get("thumbnail_url") or ""
                self._start_actual_extraction(
                    cleaned_url,
                    display_title=existing_project["display_title"],
                    thumbnail_url=thumb,
                    is_force_extract=True,
                    target_custom_id=None,
                    show_pending=False,
                )
                return
            elif action == "new_session":
                import random, string
                suffix = "".join(random.choices(string.ascii_lowercase + string.digits, k=4))
                target_custom_id = f"{existing_project['video_id']}_{suffix}"
                thumb_preview = existing_project.get("thumbnail_path") or existing_project.get("thumbnail_url") or ""
                base_title = existing_project.get("original_title") or existing_project["display_title"]
                dialog = ProjectNameDialog(base_title, thumb_preview, self)
                if dialog.exec():
                    new_name = dialog.get_name()
                    self._start_actual_extraction(
                        cleaned_url,
                        display_title=new_name,
                        thumbnail_url=existing_project.get("thumbnail_url") or "",
                        is_force_extract=True,
                        target_custom_id=target_custom_id,
                        show_pending=True,
                    )
                else:
                    self.status_label.setText("✅ 취소되었습니다.")
                return
            else:
                self.status_label.setText("✅ 취소되었습니다.")
                return
        
        # 홈 가이드 숨김 처리
        if hasattr(self, 'home_guide_widget'):
            self.home_guide_widget.hide()
            if hasattr(self, 'lyric_container'): self.lyric_container.show()
            else: self.lyric_list.show()
            
        self.is_extracting = True
        self.extract_btn.setText("취소")
        self.extract_btn.setStyleSheet("QPushButton { background-color: #c0392b; color: white; border-radius: 6px; font-weight: bold; padding: 0 16px; border: none; font-size: 13px; } QPushButton:hover { background-color: #e74c3c; } QPushButton:pressed { background-color: #a93226; }")
        self.extract_btn.setEnabled(True)
        self._set_extraction_ui_locked(True)
        
        self.status_label.setText("🔍 영상 정보 조회 중...")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()

        # 가사 리스트 영역에 진행 대기화면 장착
        self.lyric_list.clear()
        progress_item = QListWidgetItem()
        progress_item.setFlags(Qt.ItemFlag.NoItemFlags)
        progress_item.setSizeHint(QSize(0, 500))
        self.lyric_list.addItem(progress_item)
        
        self.extraction_progress_widget = ExtractionProgressWidget()
        self.lyric_list.setItemWidget(progress_item, self.extraction_progress_widget)
        self.extraction_progress_widget.set_status("🔍 유튜브 영상 정보를 가져오는 중...")
        self.extraction_progress_widget.set_progress(0)

        self.info_thread = ExtractionThread(cleaned_url)
        self.info_thread.info_signal.connect(self.on_info_ready)
        self.info_thread.error_signal.connect(self.on_extraction_error)
        self.info_thread.status_signal.connect(self.update_status)
        self.info_thread.start()

    def _clean_youtube_url(self, url):
        """유튜브 URL(watch, youtu.be, shorts, music)을 표준 형식으로 정리하거나 로컬 파일의 접두어 제거"""
        if url.startswith("file:///"):
            url = url.replace("file:///", "", 1)

        if os.path.isfile(url):
            return url

        url = url.replace("music.youtube.com", "www.youtube.com")

        try:
            parsed_url = urllib.parse.urlparse(url)
            host = parsed_url.netloc.lower()

            # youtu.be/<video_id> 단축 URL 정규화
            if host in ("youtu.be", "www.youtu.be"):
                short_id = parsed_url.path.strip("/").split("/")[0]
                if short_id:
                    return f"https://www.youtube.com/watch?v={short_id}"

            # youtube.com/shorts/<video_id> 정규화
            if "youtube.com" in host and parsed_url.path.startswith("/shorts/"):
                parts = parsed_url.path.strip("/").split("/")
                if len(parts) >= 2 and parts[1]:
                    return f"https://www.youtube.com/watch?v={parts[1]}"

            query_params = urllib.parse.parse_qs(parsed_url.query)
            if "v" not in query_params:
                return url

            video_id = query_params["v"][0]
            clean_query = urllib.parse.urlencode({"v": video_id})

            return urllib.parse.urlunparse((
                parsed_url.scheme or "https",
                parsed_url.netloc,
                parsed_url.path,
                parsed_url.params,
                clean_query,
                "",
            ))
        except Exception:
            return url

    def on_info_ready(self, video_id, original_title, thumbnail_url):
        """2단계: 정보 확인 후 이름 입력받고 실제 추출 시작"""
        url = self.url_input.text().strip()

        # 중복 확인 (비표준 URL 등 사전 검사에서 못 잡은 경우 최종 체크)
        existing_project = self.cache_manager.check_duplicate(url, video_id=video_id)
        is_force_extract = False
        target_custom_id = None
        skip_dialog = False
        new_name = None
        
        if existing_project:
            action = self._prompt_duplicate_project(existing_project)
            if action == "load":
                self._unlock_ui()
                self._load_project_by_id(existing_project['video_id'])
                return
            elif action == "overwrite":
                is_force_extract = True
                skip_dialog = True
                new_name = existing_project['display_title']
            elif action == "new_session":
                is_force_extract = True
                import random, string
                suffix = ''.join(random.choices(string.ascii_lowercase + string.digits, k=4))
                target_custom_id = f"{existing_project['video_id']}_{suffix}"
                skip_dialog = False
            else:
                self._unlock_ui()
                self._restore_view_after_cancelled_extraction("✅ 취소되었습니다.")
                return

        if not skip_dialog:
            dialog = ProjectNameDialog(original_title, thumbnail_url, self)
            if dialog.exec():
                new_name = dialog.get_name()
            else:
                self._unlock_ui()
                self._restore_view_after_cancelled_extraction("✅ 취소되었습니다.")
                return

        self._start_actual_extraction(
            url,
            display_title=new_name,
            thumbnail_url=thumbnail_url,
            is_force_extract=is_force_extract,
            target_custom_id=target_custom_id,
            show_pending=not (is_force_extract and skip_dialog),
        )
            
    def _unlock_ui(self):
        """추출 완료/오류 시 UI 잠금 해제"""
        self.is_extracting = False
        self.extraction_progress_widget = None
        self.extract_btn.setEnabled(True)
        self._set_extraction_ui_locked(False)
        self.progress_bar.hide()
        
        # 버튼 텍스트 및 스타일을 URL 입력창 상태에 맞게 자동 업데이트
        self._on_url_text_changed(self.url_input.text())

    def _remove_pending_project_item(self):
        """사이드바에 추가된 임시 추출 중(__pending__) 항목 제거"""
        for i in range(self.project_list_widget.count()):
            item = self.project_list_widget.item(i)
            if item and item.data(Qt.ItemDataRole.UserRole) == "__pending__":
                self.project_list_widget.takeItem(i)
                break

    def _restore_view_after_cancelled_extraction(self, status_message=None):
        """추출 취소/실패 시 로딩 위젯이 남지 않도록 이전 프로젝트 또는 홈 화면으로 안전 복귀"""
        self._remove_pending_project_item()
        prev_id = getattr(self, "_pre_extraction_video_id", None)
        if prev_id and self.cache_manager.get_video_by_id(prev_id):
            self._load_project_by_id(prev_id)
        else:
            self._load_home_view()
        if status_message:
            self.status_label.setText(status_message)

    def _on_url_text_changed(self, text):
        """URL 입력창의 텍스트가 바뀔 때 호출"""
        # 추출 중(is_extracting)일 때는 버튼 텍스트를 바꾸지 않고 취소 상태를 유지
        if getattr(self, 'is_extracting', False):
            return
            
        current_url = getattr(self, 'current_video_url', "")
        if current_url is None:
            current_url = ""
        if text is None:
            text = ""
            
        clean_text = text.strip()
        clean_current = current_url.strip()
        
        # 입력된 URL이 현재 선택된 곡의 URL과 같으면 '재추출', 다르면 '추출'
        if clean_current and clean_text == clean_current:
            self.extract_btn.setText("재추출")
            self.extract_btn.setStyleSheet("QPushButton { background-color: #5e35b1; color: white; border-radius: 6px; font-weight: bold; padding: 0 16px; border: none; font-size: 13px; } QPushButton:hover { background-color: #7e57c2; } QPushButton:pressed { background-color: #4527a0; }")
        else:
            self.extract_btn.setText("추출")
            self.extract_btn.setStyleSheet("QPushButton { background-color: #007acc; color: white; border-radius: 6px; font-weight: bold; padding: 0 16px; border: none; font-size: 13px; } QPushButton:hover { background-color: #0090f0; } QPushButton:pressed { background-color: #005a9e; }")

    def _on_extract_btn_clicked(self):
        """가사 추출 버튼 클릭 시 호출 (시작 또는 취소)"""
        if getattr(self, 'is_extracting', False):
            self.cancel_extraction()
        else:
            self.start_extraction_info_fetch()

    def cancel_extraction(self):
        """가사 추출 강제 취소"""
        self.status_label.setText("⏳ 추출 취소 요청 중...")
        
        # 1단계 정보 조회 중 취소
        if hasattr(self, 'info_thread') and self.info_thread and self.info_thread.isRunning():
            self.info_thread.cancel()
            self.info_thread.wait(3000)
            
        # 2단계 실제 추출 중 취소
        if hasattr(self, 'extraction_thread') and self.extraction_thread and self.extraction_thread.isRunning():
            self.extraction_thread.cancel()
            self.extraction_thread.wait(3000)
        
        self._unlock_ui()
        self._restore_view_after_cancelled_extraction("❌ 추출이 취소되었습니다.")

    def show_error_dialog(self, title, message):
        """드래그/복사가 가능한 프리미엄 오류 대화상자 표시"""
        msg_box = QMessageBox(self)
        msg_box.setIcon(QMessageBox.Icon.Warning)
        msg_box.setWindowTitle(title)
        msg_box.setText(message)
        
        # 텍스트 마우스 드래그 선택 및 키보드 복사(Ctrl+C) 활성화
        msg_box.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | 
            Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        
        # 클립보드 복사 버튼 및 확인 버튼 추가
        copy_btn = msg_box.addButton("오류 복사", QMessageBox.ButtonRole.ActionRole)
        ok_btn = msg_box.addButton("확인", QMessageBox.ButtonRole.AcceptRole)
        msg_box.setDefaultButton(ok_btn)
        
        # 스타일 시트 적용 (다크 테마 및 버튼 디자인 일치)
        msg_box.setStyleSheet("""
            QMessageBox { background-color: #1e1e1e; color: #e0e0e0; }
            QLabel { color: #e0e0e0; font-size: 13px; min-width: 300px; padding: 10px; }
            QPushButton { background-color: #3e3e42; color: white; border: 1px solid #555; border-radius: 6px; padding: 6px 16px; font-weight: bold; min-width: 70px; }
            QPushButton:hover { background-color: #007acc; border-color: #0098ff; }
            QPushButton:pressed { background-color: #005a9e; }
        """)
        
        # 복사 버튼 클릭 이벤트 핸들러
        def copy_text():
            QApplication.clipboard().setText(message)
            copy_btn.setText("복사 완료! 👍")
            copy_btn.setEnabled(False)
            
        copy_btn.clicked.connect(copy_text)
        
        msg_box.exec()

    def on_extraction_finished(self, video_id, title, audio_path, lrc_path):
        """3단계: 추출 완료 후 프로젝트 로드"""
        self._unlock_ui()
        self.status_label.setText(f"✅ '{title}' 추출 완료!")
        
        # 최근 프로젝트 목록 갱신 및 로드
        self._load_recent_projects()
        self._load_project_by_id(video_id)

    def on_extraction_error(self, error_message):
        """추출 중 에러 발생 시 처리"""
        self._unlock_ui()
        self._restore_view_after_cancelled_extraction(f"⚠️ {error_message.splitlines()[0]}")
        self.show_error_dialog("추출 오류", error_message)

    def update_progress(self, val):
        """진행률 업데이트"""
        if self.progress_bar.maximum() == 0:
            self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(val)
        if hasattr(self, 'extraction_progress_widget') and self.extraction_progress_widget:
            self.extraction_progress_widget.set_progress(val)

    def update_status(self, status_text):
        """상태 라벨 및 진행률 표시 위젯의 텍스트 실시간 업데이트"""
        self.status_label.setText(status_text)
        if hasattr(self, 'extraction_progress_widget') and self.extraction_progress_widget:
            self.extraction_progress_widget.set_status(status_text)

    # ========================================
    # 재생 제어
    # ========================================
    def _on_slider_pressed(self):
        """슬라이더 드래그 시작을 기록합니다."""
        self.is_slider_dragging = True

    def _on_slider_moved(self, pos):
        """슬라이더 드래그 또는 클릭 시 위치를 업데이트합니다."""
        self.player.setPosition(pos)
        self.time_label.setText(f"{self.format_time(pos)} / {self.format_time(self.player.duration())}")

        # 드래그 중에도 가사 하이라이트 실시간 업데이트 (체감 반응 향상을 위해 200ms 싱크 오프셋 적용)
        sync_offset = 200
        target_item = None
        for i in range(len(self.lyrics_data)-1, -1, -1):
            if (pos + sync_offset) >= self.lyrics_data[i]['time']:
                target_item = self.lyrics_data[i]['item']
                break
        
        if target_item:
            self.highlight_item(target_item)

    def _on_slider_released(self):
        """슬라이더 드래그 종료를 기록합니다."""
        self.is_slider_dragging = False

    def _on_duration_changed(self, d):
        """오디오 길이가 변경되었을 때 슬라이더 범위와 시간 레이블을 업데이트합니다."""
        self.seek_slider.setRange(0, d)
        self.time_label.setText(f"{self.format_time(self.player.position())} / {self.format_time(d)}")

    def update_time(self, pos):
        """재생 시간을 업데이트하고, 슬라이더 위치를 동기화합니다."""
        # 사용자가 슬라이더를 드래그하는 동안에는 자동 업데이트를 중지합니다.
        if self.is_slider_dragging:
            return

        self.time_label.setText(f"{self.format_time(pos)} / {self.format_time(self.player.duration())}")
        self.seek_slider.blockSignals(True)
        self.seek_slider.setValue(pos)
        self.seek_slider.blockSignals(False)
        
        # 가사 하이라이트 업데이트 (오디오 디코딩 및 UI 렌더링 딜레이 보정을 위해 200ms 싱크 오프셋 적용)
        sync_offset = 200
        target_item = None
        for i in range(len(self.lyrics_data)-1, -1, -1):
            if (pos + sync_offset) >= self.lyrics_data[i]['time']:
                target_item = self.lyrics_data[i]['item']
                break
        
        if target_item:
            self.highlight_item(target_item)
            
            # 자동 스크롤 활성화 시 스크롤 이동
            if hasattr(self, 'auto_scroll_btn') and self.auto_scroll_btn.isChecked():
                self._is_programmatic_scroll = True
                self.lyric_list.scrollToItem(target_item, QAbstractItemView.ScrollHint.PositionAtCenter)
                self._is_programmatic_scroll = False

    def highlight_item(self, item):
        """가사 줄 강조 표시"""
        try:
            new_widget = self.lyric_list.itemWidget(item)
            if self.active_widget != new_widget:
                if self.active_widget:
                    try:
                        self.active_widget.set_highlight(False)
                    except RuntimeError:
                        pass  # 위젯이 이미 삭제된 경우 무시
                if new_widget:
                    new_widget.set_highlight(True)
                self.active_widget = new_widget
        except RuntimeError:
            self.active_widget = None

    def on_row_focus(self, item):
        """가사 줄 포커스"""
        self.highlight_item(item)
        self.lyric_list.setCurrentItem(item)

    def format_time(self, ms):
        """밀리초를 MM:SS.CC 형식으로 변환"""
        s, ms_part = ms // 1000, (ms % 1000) // 10
        return f"{s//60:02d}:{s%60:02d}.{ms_part:02d}"

    def item_clicked(self, item):
        """가사 줄 클릭 시 해당 시간으로 이동"""
        if self.player.source().isEmpty():
            return
        match = re.search(r'\[(\d{2}):(\d{2})\.(\d{2,3})\]', item.text())
        if match:
            m, s, ms_str = int(match.group(1)), int(match.group(2)), match.group(3)
            # 센티초(두 자리)는 *10 보정하여 밀리초로 환산, 세 자리는 그대로 사용 (0.5초 조기 시작 버그 해결)
            ms = int(ms_str) * 10 if len(ms_str) == 2 else int(ms_str)
            self.player.setPosition((m * 60 + s) * 1000 + ms)
            self.player.play()
            self.play_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPause))

    def _on_playback_state_changed(self, state):
        """재생 상태 변경에 따라 재생/일시정지 버튼 아이콘을 자동 동기화"""
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self.play_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPause))
        else:
            self.play_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay))

    def _on_player_error(self, error, error_string):
        """오디오 재생 오류 표시"""
        if error != QMediaPlayer.Error.NoError:
            self.status_label.setText(f"⚠️ 오디오 재생 오류: {error_string}")

    def toggle_play(self):
        """재생/일시정지 토글"""
        if self.player.source().isEmpty():
            self.status_label.setText("⚠️ 재생할 곡을 선택하거나 새로운 가사를 먼저 추출해 주세요.")
            return
            
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    # ========================================
    # 미리보기 및 저장
    # ========================================
    def show_preview(self):
        """미리보기 및 내보내기 창 표시 (현재 곡명을 기본 파일명으로 지정)"""
        self._sync_focused_lyric_row(allow_sort=False)
        text = "\n".join([self.lyric_list.item(i).text() for i in range(self.lyric_list.count())])
        safe_stem = self.cache_manager._get_safe_filename(self.current_project_title) or "lyrics"
        PreviewSaveDialog(text, self, default_filename=f"{safe_stem}.lrc").exec()

    def update_lyrics_sync_data(self):
        """가사 동기화 데이터 업데이트"""
        self.lyrics_data = []
        for i in range(self.lyric_list.count()):
            item = self.lyric_list.item(i)
            match = re.search(r'\[(\d{2}):(\d{2})\.(\d{2,3})\]', item.text())
            if match:
                m, s, ms_str = int(match.group(1)), int(match.group(2)), match.group(3)
                ms = int(ms_str) * 10 if len(ms_str) == 2 else int(ms_str)
                self.lyrics_data.append({'time': (m * 60 + s) * 1000 + ms, 'item': item})

    def sort_lyrics_by_time(self, scroll_to_edited=False):
        """가사 리스트를 타임스탬프 시간순으로 자동 정렬"""
        # clear() 이후 C++ 삭제 객체 접근(RuntimeError)을 막기 위해 미리 텍스트 문자열만 복사해 둠
        current_item = self.lyric_list.currentItem()
        current_item_text = current_item.text() if current_item else None
        focused_widget = QApplication.focusWidget()
        
        # 현재 텍스트들을 파싱
        items_data = []
        for i in range(self.lyric_list.count()):
            item = self.lyric_list.item(i)
            text = item.text()
            
            match = re.search(r'\[(\d{2}):(\d{2})\.(\d{2,3})\]', text)
            if match:
                m, s, ms_str = int(match.group(1)), int(match.group(2)), match.group(3)
                ms = int(ms_str) * 10 if len(ms_str) == 2 else int(ms_str)
                total_ms = (m * 60 + s) * 1000 + ms
            else:
                total_ms = -1
            
            items_data.append((total_ms, text))
            
        sorted_items = sorted(items_data, key=lambda x: x[0])
        
        original_texts = [self.lyric_list.item(i).text() for i in range(self.lyric_list.count())]
        sorted_texts = [item[1] for item in sorted_items]
        
        if original_texts != sorted_texts:
            active_col = None
            cursor_pos = 0
            if isinstance(focused_widget, QLineEdit):
                cursor_pos = focused_widget.cursorPosition()
                parent_widget = focused_widget.parent()
                if hasattr(parent_widget, 'ts_input') and parent_widget.ts_input == focused_widget:
                    active_col = "ts"
                elif hasattr(parent_widget, 'lyric_input') and parent_widget.lyric_input == focused_widget:
                    active_col = "lyric"
            
            scroll_pos = self.lyric_list.verticalScrollBar().value()
            
            # 검색 결과 참조는 삭제된 아이템을 가리키게 되므로 초기화
            self._clear_search_highlight()
            self.search_results = []
            self.current_search_idx = -1
            self.search_count_label.setText("0/0")
            
            self.lyric_list.blockSignals(True)
            self.lyric_list.clear()
            self.active_widget = None
            
            target_restore_item = None
            
            for idx, (t_ms, text) in enumerate(sorted_items):
                self.add_lyric_item(text)
                if current_item_text is not None and text == current_item_text and target_restore_item is None:
                    target_restore_item = self.lyric_list.item(idx)
            
            self.lyric_list.blockSignals(False)
            self.update_lyrics_sync_data()
            
            if target_restore_item:
                self.lyric_list.setCurrentItem(target_restore_item)
                if scroll_to_edited:
                    self._is_programmatic_scroll = True
                    self.lyric_list.scrollToItem(target_restore_item, QAbstractItemView.ScrollHint.PositionAtCenter)
                    self._is_programmatic_scroll = False
                else:
                    self.lyric_list.verticalScrollBar().setValue(scroll_pos)
                row_widget = self.lyric_list.itemWidget(target_restore_item)
                if row_widget:
                    if active_col == "ts":
                        row_widget.ts_input.setFocus()
                        row_widget.ts_input.setCursorPosition(cursor_pos)
                    elif active_col == "lyric":
                        row_widget.lyric_input.setFocus()
                        row_widget.lyric_input.setCursorPosition(cursor_pos)
            else:
                self.lyric_list.verticalScrollBar().setValue(scroll_pos)
        else:
            self.update_lyrics_sync_data()

    # ========================================
    # 자동 저장 및 최근 작업
    # ========================================
    def _add_pending_project_item(self, display_title, thumbnail_url):
        """추출 시작 시 목록 상단에 '추출 중' 임시 항목 표시"""
        # 기존 pending 항목 제거
        for i in range(self.project_list_widget.count()):
            item = self.project_list_widget.item(i)
            if item and item.data(Qt.ItemDataRole.UserRole) == "__pending__":
                self.project_list_widget.takeItem(i)
                break
        
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, "__pending__")
        
        # 임시 위젯: 이름 앞에 ⏳ 표시
        widget = ProjectItemWidget(f"⏳ {display_title}", "__pending__", thumbnail_url, self, is_pending=True)
        item.setSizeHint(QSize(0, 60))
        self.project_list_widget.insertItem(1, item)  # 홈 버튼(0번) 바로 아래인 1번에 삽입
        self.project_list_widget.setItemWidget(item, widget)
        self.project_list_widget.scrollToTop()

    def _load_recent_projects(self):
        """최근 작업 목록 로드"""
        current_selected_id = self.current_video_id
        self.project_list_widget.clear()
        
        # 상단에 🏠 홈 항목 추가
        home_item = QListWidgetItem()
        home_item.setData(Qt.ItemDataRole.UserRole, "__home__")
        home_widget = ProjectItemWidget("홈", "__home__", "", self)
        home_item.setSizeHint(QSize(0, 52))
        self.project_list_widget.addItem(home_item)
        self.project_list_widget.setItemWidget(home_item, home_widget)
        
        videos = self.cache_manager.get_all_cached_videos()
        for video in videos:
            display_text = video.get("display_title", "Unknown")
            video_id = video.get("video_id")
            thumbnail = video.get("thumbnail_path") or video.get("thumbnail_url", "")
            
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, video_id)

            widget = ProjectItemWidget(display_text, video_id, thumbnail, self, video_data=video)
            widget.rename_requested.connect(self._handle_rename_request)
            widget.delete_requested.connect(self._handle_delete_request)
            widget.open_folder_requested.connect(self._handle_open_folder_request)
            widget.open_url_requested.connect(self._handle_open_url_request)
            
            item.setSizeHint(QSize(0, 62))
            self.project_list_widget.addItem(item)
            self.project_list_widget.setItemWidget(item, widget)

        # 이전에 선택했던 아이템을 다시 선택
        if current_selected_id:
            for i in range(self.project_list_widget.count()):
                item = self.project_list_widget.item(i)
                if item.data(Qt.ItemDataRole.UserRole) == current_selected_id:
                    item.setSelected(True)
                    self.project_list_widget.scrollToItem(item)
                    break
    
    def _on_project_selected(self, item):
        """프로젝트 목록에서 항목 선택 시"""
        video_id = item.data(Qt.ItemDataRole.UserRole)
        if video_id == "__pending__":
            # 추출 중 항목 클릭: 추출 실황 안내 표시
            self.lyric_list.clear()
            self.player.setSource(QUrl()) # 소스 해제
            self.seek_slider.setRange(0, 0)
            self.seek_slider.setValue(0)
            self.time_label.setText("00:00.00 / 00:00.00")
            self.project_info_container.hide()
            return
        if video_id == "__home__":
            self._load_home_view()
            return
        if video_id:
            self._load_project_by_id(video_id)

    def _set_lyric_header_title(self, title=""):
        """사이드바를 접어도 현재 편집 중인 곡명을 알 수 있도록 가사 상단 제목 갱신"""
        if title:
            short_title = title if len(title) <= 42 else title[:41] + "…"
            self.lyric_title_label.setText(short_title)
            self.lyric_title_label.setToolTip(title)
        else:
            self.lyric_title_label.setText("추출된 가사")
            self.lyric_title_label.setToolTip("")
            if hasattr(self, "save_badge_label"):
                self.save_badge_label.setText("")

    def _load_home_view(self):
        """처음 홈 화면(가이드 안내 및 비워진 상태)으로 이동"""
        self._flush_pending_autosave()
        self._clear_undo_history()
        self.current_video_id = None
        self.current_video_url = ""
        self.current_project_title = ""
        self.current_project_path = None
        self._set_lyric_header_title("")
        
        self.url_input.clear()
        self.player.setSource(QUrl()) # 소스를 비워 안전하게 파일 잠금 해제
        self.seek_slider.setRange(0, 0)
        self.seek_slider.setValue(0)
        self.time_label.setText("00:00.00 / 00:00.00")
        self.project_info_container.hide()
        
        # 가사 리스트 비우기
        self.lyric_list.clear()
        self.update_lyrics_sync_data()
        
        # 홈 가이드 카드 활성화, 가사 리스트 숨김
        if hasattr(self, 'home_guide_widget'):
            self.home_guide_widget.show()
            if hasattr(self, 'lyric_container'): self.lyric_container.hide()
            else: self.lyric_list.hide()
        
        self.status_label.setText("준비 완료")
        self.play_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay))

    def _open_local_file(self):
        """로컬 오디오 파일 선택 다이얼로그 열기"""
        file_path, _ = QFileDialog.getOpenFileName(
            self, "로컬 오디오 파일 선택", "", 
            "Audio Files (*.mp3 *.wav *.m4a *.wma *.ogg *.flac);;All Files (*)"
        )
        if file_path:
            # 역슬래시를 슬래시로 변경하여 통일된 경로 폼 유지
            clean_path = file_path.replace('\\', '/')
            self.url_input.setText(clean_path)
            self.status_label.setText(f"🎵 로컬 파일 선택됨: {os.path.basename(clean_path)}")
            # [UX 개선] 로컬 파일 선택 완료 즉시 AI 가사 추출 프로세스 연동 시작
            self.start_extraction_info_fetch()

    def _on_lyric_item_clicked(self, item):
        """가사 리스트 아이템 클릭 시 호출"""
        text = item.text()
        if "📂" in text:
            self._open_cache_folder()

    def _open_cache_folder(self):
        """가사가 저장되는 로컬 폴더 열기"""
        cache_dir = os.path.join(self.cache_manager.project_root, "downloads")
        if not os.path.exists(cache_dir):
            os.makedirs(cache_dir, exist_ok=True)
        os.startfile(cache_dir)

    def _set_project_info_links(self, project_dir, url):
        """사이드바 하단의 프로젝트 경로 및 원본 링크 라벨을 안전하게(HTML 이스케이프) 갱신"""
        file_href = html.escape(QUrl.fromLocalFile(os.path.abspath(project_dir)).toString(), quote=True)
        safe_dir_text = html.escape(project_dir)
        self.project_path_label.setText(
            f"<a href='{file_href}' style='color: #3498db; text-decoration: underline;'>{safe_dir_text}</a>"
        )

        if url and url.startswith(("http://", "https://")):
            safe_href = html.escape(url, quote=True)
            safe_url_text = html.escape(url)
            self.project_link_label.setText(
                f"<a href='{safe_href}' style='color: #3498db; text-decoration: underline;'>{safe_url_text}</a>"
            )
            self.project_link_label.show()
        elif url and url != "recovered_local_folder":
            self.project_link_label.setText(html.escape(url))
            self.project_link_label.show()
        else:
            self.project_link_label.clear()
            self.project_link_label.hide()

    def _load_project_by_id(self, video_id):
        """video_id를 기반으로 프로젝트 로드"""
        self._flush_pending_autosave()
        self._clear_undo_history()
        video_data = self.cache_manager.get_video_by_id(video_id)
        if not video_data:
            self.status_label.setText("⚠️ 프로젝트 정보를 찾을 수 없습니다.")
            self.project_info_container.hide()
            self.current_project_path = None
            return

        # 홈 가이드 숨김 처리
        if hasattr(self, 'home_guide_widget'):
            self.home_guide_widget.hide()
            if hasattr(self, 'lyric_container'): self.lyric_container.show()
            else: self.lyric_list.show()

        self.current_video_id = video_id
        raw_url = video_data.get("url", "")
        self.current_video_url = "" if raw_url == "recovered_local_folder" else raw_url
        self.current_project_title = video_data.get("display_title", "Unknown")
        self._set_lyric_header_title(self.current_project_title)
        if hasattr(self, "save_badge_label"):
            self.save_badge_label.setText("저장됨")
            self.save_badge_label.setStyleSheet("color: #777; font-size: 11px; padding-left: 4px;")
        lyrics_path = video_data.get("lyrics_path", "")
        audio_path = video_data.get("audio_path", "")

        # 프로젝트 경로 정보 업데이트
        project_dir = video_data.get("project_folder") or (os.path.dirname(lyrics_path) if lyrics_path else "")
        if project_dir and os.path.isdir(project_dir):
            self.current_project_path = project_dir
            self._set_project_info_links(project_dir, raw_url)
            self.project_info_container.show()
        else:
            self.project_info_container.hide()
            self.current_project_path = None
        
        # 검색 상태 초기화 후 가사 파일 로드
        self._clear_search_highlight()
        self.search_results = []
        self.current_search_idx = -1
        self.search_count_label.setText("0/0")
        self.lyric_list.clear()
        if lyrics_path and os.path.exists(lyrics_path):
            with open(lyrics_path, 'r', encoding='utf-8') as f:
                for line in f:
                    if line.strip():
                        self.add_lyric_item(line.strip())
        self.update_lyrics_sync_data()
        
        # 오디오 파일 로드
        self.player.setSource(QUrl())
        self.seek_slider.setRange(0, 0)
        self.seek_slider.setValue(0)
        self.time_label.setText("00:00.00 / 00:00.00")
        if audio_path and os.path.exists(audio_path):
            self.player.setSource(QUrl.fromLocalFile(os.path.abspath(audio_path)))
        
        # 프로젝트 로드 시 재생 상태 초기화
        self.play_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
        
        self.status_label.setText(f"✅ 로드됨: {self.current_project_title}")
        self.url_input.setText(self.current_video_url)

        # 현재 로드된 프로젝트를 목록에서 선택된 것으로 표시
        for i in range(self.project_list_widget.count()):
            item = self.project_list_widget.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == video_id:
                item.setSelected(True)
                self.project_list_widget.scrollToItem(item)
                break

    def _filter_projects(self):
        """프로젝트 목록을 검색어로 필터링 (홈 항목은 항상 유지)"""
        search_text = self.project_search_input.text().lower().strip()
        for i in range(self.project_list_widget.count()):
            item = self.project_list_widget.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == "__home__":
                item.setHidden(False)
                continue
            widget = self.project_list_widget.itemWidget(item)
            if widget:
                item_text = widget.text().lower()
                item.setHidden(bool(search_text) and (search_text not in item_text))

    def _clear_search_highlight(self):
        """이전 검색 강조 표시 제거"""
        if hasattr(self, 'current_search_widget') and self.current_search_widget:
            try:
                self.current_search_widget.set_search_highlight(False)
            except RuntimeError:
                pass
        self.current_search_widget = None

    def _on_search_text_changed(self, text):
        if not text:
            self._clear_search_highlight()
            self.search_results = []
            self.current_search_idx = -1
            self.search_count_label.setText("0/0")

    def _search_lyrics(self):
        """가사 리스트를 검색하고 매칭된 항목 위치를 찾음"""
        text = self.lyric_search_input.text()
        
        # 검색 시 수동 스크롤 모드로 전환
        if text.strip() and self.auto_scroll_btn.isChecked():
            self.auto_scroll_btn.setChecked(False)
            self._update_auto_scroll_ui()

        # 이전 검색 초기화
        self._clear_search_highlight()
        self.search_results = []
        self.current_search_idx = -1
        
        # 띄어쓰기 무시를 위해 공백 제거
        query = text.lower().replace(" ", "")
        if not query:
            self.search_count_label.setText("0/0")
            return
            
        for i in range(self.lyric_list.count()):
            item = self.lyric_list.item(i)
            widget = self.lyric_list.itemWidget(item)
            if widget and hasattr(widget, 'lyric_input'):
                # 띄어쓰기 무시를 위해 비교 대상 텍스트에서도 공백 제거
                lyric_text = widget.lyric_input.text().lower().replace(" ", "")
                if query in lyric_text:
                    self.search_results.append(item)
                    
        if self.search_results:
            self.current_search_idx = 0
            self._update_search_ui()
            self._scroll_to_search_result()
        else:
            self.search_count_label.setText("0/0")

    def _search_prev(self):
        if not self.search_results: return
        self.current_search_idx = (self.current_search_idx - 1) % len(self.search_results)
        self._update_search_ui()
        self._scroll_to_search_result()

    def _search_next(self):
        if not self.search_results: return
        self.current_search_idx = (self.current_search_idx + 1) % len(self.search_results)
        self._update_search_ui()
        self._scroll_to_search_result()

    def _update_search_ui(self):
        if self.search_results:
            self.search_count_label.setText(f"{self.current_search_idx + 1}/{len(self.search_results)}")
        else:
            self.search_count_label.setText("0/0")

    def _scroll_to_search_result(self):
        """검색된 행으로 이동 및 시각적 강조"""
        self._clear_search_highlight()
        
        if 0 <= self.current_search_idx < len(self.search_results):
            item = self.search_results[self.current_search_idx]
            
            # 아이템이 삭제되거나 잃어버린 경우 방어 코드
            if self.lyric_list.row(item) == -1:
                return
                
            self._is_programmatic_scroll = True
            self.lyric_list.scrollToItem(item, QAbstractItemView.ScrollHint.PositionAtCenter)
            self._is_programmatic_scroll = False
            
            # 독립적인 검색 강조 효과 적용
            widget = self.lyric_list.itemWidget(item)
            if widget:
                widget.set_search_highlight(True)
                self.current_search_widget = widget

    def _sync_focused_lyric_row(self, allow_sort=False):
        """현재 포커스된 가사 행(QLineEdit)의 미확정 입력을 즉시 아이템에 반영"""
        focused = QApplication.focusWidget()
        if isinstance(focused, QLineEdit):
            parent = focused.parent()
            if hasattr(parent, "sync_to_item"):
                return bool(parent.sync_to_item(allow_sort=allow_sort))
        return False

    def save_project(self):
        """현재 프로젝트를 수동으로 저장 (Ctrl+S)"""
        if self.current_video_id:
            self._sync_focused_lyric_row(allow_sort=True)
            self._autosave_timer.stop()
            self._autosave_lyrics()
            if hasattr(self, "save_badge_label"):
                self.save_badge_label.setText("저장됨")
                self.save_badge_label.setStyleSheet("color: #6bbf7a; font-size: 11px; padding-left: 4px;")
            self.status_label.setText("저장되었습니다.")
        else:
            self.status_label.setText("저장할 프로젝트가 열려있지 않습니다.")

    def _handle_open_folder_request(self, video_id):
        """사이드바 우클릭/메뉴에서 해당 프로젝트 폴더 열기"""
        video_data = self.cache_manager.get_video_by_id(video_id)
        if not video_data:
            return
        folder = video_data.get("project_folder") or os.path.dirname(video_data.get("lyrics_path", ""))
        if folder and os.path.isdir(folder):
            os.startfile(folder)
        else:
            self.status_label.setText("⚠️ 프로젝트 폴더를 찾을 수 없습니다.")

    def _handle_open_url_request(self, video_id):
        """사이드바 우클릭/메뉴에서 해당 프로젝트의 원본 유튜브 링크 열기"""
        video_data = self.cache_manager.get_video_by_id(video_id)
        if not video_data:
            return
        url = video_data.get("url", "")
        if url and url.startswith(("http://", "https://")):
            webbrowser.open(url)

    def _handle_rename_request(self, video_id, new_name):
        """ProjectItemWidget에서 이름 변경 요청 처리"""
        is_current = (self.current_video_id == video_id)
        saved_pos = 0
        was_playing = False

        if is_current:
            self._flush_pending_autosave()
            saved_pos = self.player.position()
            was_playing = (self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState)
            # 현재 열려있는 프로젝트일 때만 오디오 파일 잠금 해제
            self.player.setSource(QUrl())

        success, message = self.cache_manager.rename_project(video_id, new_name)

        if success:
            self.status_label.setText(f"✅ 이름 변경 완료: {new_name}")
            if is_current:
                self.current_project_title = new_name
                self._set_lyric_header_title(new_name)
                video_data = self.cache_manager.get_video_by_id(video_id)
                if video_data:
                    project_dir = video_data.get("project_folder") or os.path.dirname(video_data.get("lyrics_path", ""))
                    self.current_project_path = project_dir
                    if project_dir:
                        self._set_project_info_links(project_dir, video_data.get("url", ""))
                    new_audio_path = video_data.get("audio_path", "")
                    if new_audio_path and os.path.exists(new_audio_path):
                        self.player.setSource(QUrl.fromLocalFile(os.path.abspath(new_audio_path)))
                        if saved_pos > 0:
                            self.player.setPosition(saved_pos)
                        if was_playing:
                            self.player.play()
        else:
            # 실패 시 현재 프로젝트 오디오 원복
            if is_current:
                video_data = self.cache_manager.get_video_by_id(video_id)
                if video_data and os.path.exists(video_data.get("audio_path", "")):
                    self.player.setSource(QUrl.fromLocalFile(os.path.abspath(video_data["audio_path"])))
                    if saved_pos > 0:
                        self.player.setPosition(saved_pos)
            self.show_error_dialog("이름 변경 오류", message)
            self._load_recent_projects()

    def _handle_delete_request(self, video_id):
        """ProjectItemWidget에서 프로젝트 삭제 요청 처리"""
        reply = QMessageBox.question(self, "프로젝트 삭제", 
                                     "이 프로젝트를 목록에서 완전히 삭제하시겠습니까?\n(폴더 및 다운로드된 파일도 함께 삭제됩니다.)", 
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            # 현재 선택된 프로젝트를 삭제하는 경우 홈 화면으로 이동
            if self.current_video_id == video_id:
                self._load_home_view()
            
            # 삭제 실행 및 목록 갱신
            success, msg = self.cache_manager.delete_project(video_id)
            if success:
                self.status_label.setText("✅ 프로젝트가 목록에서 삭제되었습니다.")
            else:
                self.show_error_dialog("삭제 오류", msg)
                
            self._load_recent_projects()

    def toggle_project_list_visibility(self):
        """프로젝트 목록 패널의 보이기/숨기기 토글"""
        is_visible = self.project_list_container.isVisible()
        self.project_list_container.setVisible(not is_visible)
    
    def _flush_pending_autosave(self):
        """포커스된 마지막 편집 줄과 대기 중인 자동 저장 타이머를 즉시 저장"""
        changed = self._sync_focused_lyric_row(allow_sort=False)
        if changed or (hasattr(self, "_autosave_timer") and self._autosave_timer.isActive()):
            if hasattr(self, "_autosave_timer"):
                self._autosave_timer.stop()
            self._autosave_lyrics()

    def _trigger_autosave(self):
        """자동 저장 트리거 (2초 후 저장)"""
        if hasattr(self, "save_badge_label") and self.current_video_id:
            self.save_badge_label.setText("편집 중...")
            self.save_badge_label.setStyleSheet("color: #d4a756; font-size: 11px; padding-left: 4px;")
        self._autosave_timer.stop()
        self._autosave_timer.start(2000)
    
    def _autosave_lyrics(self):
        """가사 자동 저장"""
        if self.current_video_id and not self.is_extracting:
            lyrics_text = "\n".join([self.lyric_list.item(i).text() for i in range(self.lyric_list.count())])
            if self.cache_manager.update_lyrics_file(self.current_video_id, lyrics_text):
                if hasattr(self, "save_badge_label"):
                    self.save_badge_label.setText("자동 저장됨")
                    self.save_badge_label.setStyleSheet("color: #6bbf7a; font-size: 11px; padding-left: 4px;")
            else:
                if hasattr(self, "save_badge_label"):
                    self.save_badge_label.setText("저장 실패")
                    self.save_badge_label.setStyleSheet("color: #e74c3c; font-size: 11px; padding-left: 4px;")
                self.status_label.setText("저장 실패")

    def closeEvent(self, event):
        """앱 종료 시 설정·자동저장 플러시 및 백그라운드 스레드/프로세스 안전 정리"""
        self._flush_pending_autosave()
        self._save_user_settings()

        if hasattr(self, "info_thread") and self.info_thread and self.info_thread.isRunning():
            self.info_thread.cancel()
            self.info_thread.wait(3000)

        if hasattr(self, "extraction_thread") and self.extraction_thread and self.extraction_thread.isRunning():
            self.extraction_thread.cancel()
            self.extraction_thread.wait(3000)

        app = QApplication.instance()
        if app and hasattr(app, "active_thumb_threads"):
            for t in list(app.active_thumb_threads):
                try:
                    t.quit()
                    t.wait(1000)
                except Exception:
                    pass

        if hasattr(self, "player"):
            self.player.stop()
            self.player.setSource(QUrl())

        super().closeEvent(event)

    def keyPressEvent(self, event):
        """전역 키보드 단축키 처리"""
        # LyricRowWidget의 QLineEdit에 포커스가 있을 때는 단축키를 무시
        if isinstance(QApplication.focusWidget(), QLineEdit):
            super().keyPressEvent(event)
            return

        if event.isAutoRepeat():
            return  # 연속 입력 무시
        
        if event.key() == Qt.Key.Key_Space:
            # 스페이스: 재생/일시정지
            self.toggle_play()
        elif event.key() == Qt.Key.Key_Left:
            # ← : 5초 뒤로
            self.player.setPosition(max(0, self.player.position() - 5000))
        elif event.key() == Qt.Key.Key_Right:
            # → : 5초 앞으로
            self.player.setPosition(min(self.player.duration(), self.player.position() + 5000))
        elif event.key() == Qt.Key.Key_Up:
            # ↑ : 볼륨 5% 증가
            self.volume_slider.setValue(min(100, self.volume_slider.value() + 5))
        elif event.key() == Qt.Key.Key_Down:
            # ↓ : 볼륨 5% 감소
            self.volume_slider.setValue(max(0, self.volume_slider.value() - 5))
        elif event.key() == Qt.Key.Key_Home:
            # Home: 처음부터 재생
            self.player.setPosition(0)
            self.player.play()
            self.play_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPause))
        elif event.key() == Qt.Key.Key_End:
            # End: 마지막으로 이동
            self.player.setPosition(self.player.duration())
        else:
            super().keyPressEvent(event)

    # ========================================
    # 드래그 앤 드롭 (파일 추가)
    # ========================================
    def dragEnterEvent(self, event):
        """오디오 파일이 드래그될 때만 허용"""
        if not self.is_extracting and event.mimeData().hasUrls():
            for u in event.mimeData().urls():
                local_path = u.toLocalFile()
                if local_path and os.path.isfile(local_path) and local_path.lower().endswith(AUDIO_EXTENSIONS):
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def _toggle_spacing_check(self, checked):
        """띄어쓰기 오류 표기 토글 핸들러"""
        for i in range(self.lyric_list.count()):
            item = self.lyric_list.item(i)
            widget = self.lyric_list.itemWidget(item)
            if widget:
                widget.set_spacing_check_enabled(checked)

    def dropEvent(self, event):
        """오디오 파일이 드래그 앤 드롭 되었을 때 자동 추출 시작"""
        if self.is_extracting:
            super().dropEvent(event)
            return

        urls = event.mimeData().urls()
        if urls:
            file_path = urls[0].toLocalFile()
            if os.path.isfile(file_path):
                if file_path.lower().endswith(AUDIO_EXTENSIONS):
                    clean_path = file_path.replace("\\", "/")
                    self.url_input.setText(clean_path)
                    self.status_label.setText(f"🎵 로컬 파일 선택됨: {os.path.basename(clean_path)}")
                    self.start_extraction_info_fetch()
                else:
                    supported = ", ".join(AUDIO_EXTENSIONS)
                    self.status_label.setText(f"⚠️ 지원하지 않는 파일 형식입니다. ({supported})")
        super().dropEvent(event)
