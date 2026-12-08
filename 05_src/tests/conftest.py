# -*- coding: utf-8 -*-
"""测试环境：不烧真实 API、不写真实档案、API 鉴权关闭。"""
import os
import tempfile

os.environ.setdefault("ANXIN_LLM_EAGER", "0")
os.environ.setdefault("ANXIN_AUTH", "0")
os.environ.setdefault("ANXIN_HOME", tempfile.mkdtemp(prefix="anxin-test-"))
