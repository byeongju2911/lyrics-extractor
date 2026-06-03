#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
QuickLRC Pro - YouTube 가사 자동 추출 에디터

Main entry point for the application.
"""

import sys
from PyQt6.QtWidgets import QApplication
from src.ui.main_window import LrcEditor


def main():
    """애플리케이션 메인 함수"""
    app = QApplication(sys.argv)
    editor = LrcEditor()
    editor.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()
