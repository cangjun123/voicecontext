from __future__ import annotations

from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QTableWidget,
    QTextEdit,
    QWidget,
)


_language = "en"


ZH_CN = {
    "Prompt composer": "提示词合成器",
    "Workspace": "工作台",
    "History": "历史记录",
    "Browse saved prompts and transcripts": "浏览已保存的提示词和转写",
    "Settings": "设置",
    "Ready for a voice session": "可以开始语音会话",
    "Listening and watching the clipboard": "正在听取语音并监控剪贴板",
    "Recording paused; clipboard capture remains active": "录音已暂停，剪贴板捕获仍在运行",
    "Transcribing and composing the final prompt": "正在转写并合成最终提示词",
    "Prompt is ready": "提示词已就绪",
    "Prompt ready via LLM: {model} ({latency} ms)": "提示词已就绪 · LLM：{model}（{latency} ms）",
    "Prompt ready via streaming LLM: {model} ({latency} ms)": "提示词已就绪 · 流式 LLM：{model}（{latency} ms）",
    "Tokens: {input} in / {output} out": "Token：输入 {input} / 输出 {output}",
    "LLM failed; rule composer was used": "LLM 调用失败，已使用规则合成器",
    "Prompt ready via rule composer": "提示词已就绪 · 规则合成器",
    "Prompt ready from ASR transcript": "已直接使用 ASR 转写结果",
    "Completed": "已完成",
    "Completed · Copied": "已完成 · 已复制",
    "Completed · Not copied": "已完成 · 未复制",
    "Completed · Copy failed": "已完成 · 复制失败",
    "Completed · Copied, original will be restored": "已完成 · 已复制，稍后恢复原剪贴板",
    "{count} references · Click to edit": "{count} 个引用 · 点击编辑",
    "{count} references · Double-click to edit · × to dismiss": "{count} 个引用 · 双击原地编辑 · × 关闭",
    "Editing · Ctrl+Enter to save & copy": "原地编辑 · Ctrl+Enter 保存并复制",
    "Dismiss": "关闭",
    "Armed": "准备中",
    "Starting microphone and speech recognition...": "正在启动麦克风和语音识别...",
    "Starting microphone and speech recognition": "正在启动麦克风和语音识别",
    "Starting the microphone...": "正在启动麦克风...",
    "A prompt is being generated. Use the cancel shortcut to discard it.": "正在生成提示词，可按取消快捷键放弃。",
    "Finishing as soon as the microphone is ready...": "麦克风就绪后将立即结束并合成...",
    "Restarting the microphone...": "正在重新启动麦克风...",
    "Finalizing the previous speech segment...": "正在结束上一段语音识别...",
    "Generation failed": "生成失败",
    "No speech was recognized.": "未识别到语音内容。",
    "Transcript and {count} references were preserved": "转写和 {count} 个引用已保留",
    "Transcript and {count} references were preserved · Double-click to retry": "转写和 {count} 个引用已保留 · 双击进入工作台重试",
    "Already occupied by another application": "已被其他应用程序占用",
    "{count} references": "{count} 个引用",
    "succeeded": "成功",
    "listening": "听取中",
    "failed": "失败",
    "unknown": "未知",
    "LLM failed": "LLM 失败",
    "Rule composer": "规则合成",
    "ASR transcript": "ASR 转写直出",
    "Clipboard verified": "剪贴板已验证",
    "Clipboard copy failed": "剪贴板复制失败",
    "Clipboard not requested": "未请求复制",
    "Clipboard skipped": "已跳过剪贴板",
    "Clipboard pending": "正在写入剪贴板",
    "The session encountered an error": "会话遇到错误",
    "Idle": "空闲",
    "Listening": "正在听取",
    "Paused": "已暂停",
    "Composing": "正在合成",
    "PromptReady": "提示词就绪",
    "Error": "错误",
    "Start": "开始",
    "Pause": "暂停",
    "Resume": "继续",
    "Compose": "结束并合成",
    "Live transcript": "实时转写",
    "Final and partial speech recognition output": "显示最终及流式语音识别结果",
    "Speech appears here while listening.": "语音内容会在听取时显示于此。",
    "References": "引用内容",
    "Copy code, errors, paths, or URLs during a session.": "在会话中复制代码、错误、路径或网址即可捕获。",
    "Prompt preview": "提示词预览",
    "Editable before copying or pasting": "复制或粘贴前可以继续编辑",
    "The composed prompt appears here.": "合成后的提示词会显示于此。",
    "Copy": "复制",
    "Save and copy": "保存并复制",
    "Paste": "粘贴",
    "Regenerate": "重新生成",
    "Export prompt as Markdown": "将提示词导出为 Markdown",
    "Session history": "会话历史",
    "Saved prompts and their source transcripts": "已保存的提示词及其原始转写",
    "Time": "时间",
    "Transcript": "转写",
    "Source": "来源",
    "Open in workspace": "在工作台中打开",
    "Delete": "删除",
    "captured": "条",
    "Delete session": "删除会话",
    "Delete this session from local history?": "从本地历史中删除此会话？",
    "View or edit reference": "查看或编辑引用",
    "Delete reference": "删除引用",
    "Label": "名称",
    "Type": "类型",
    "File": "文件",
    "Code": "代码",
    "Log": "日志",
    "URL": "网址",
    "Text": "文本",
    "Unknown source": "未知来源",
    "Start listening": "开始听取",
    "Stop and compose": "停止并合成",
    "Show window": "显示窗口",
    "Recent prompts": "最近提示词",
    "Exit": "退出",
    "Prompt copied": "提示词已复制",
    "Transcribing and preparing your prompt...": "正在转写并生成提示词...",
    "Regenerating prompt...": "正在重新生成提示词...",
    "Session cancelled": "会话已取消",
    "Edit": "编辑",
    "Listening for speech...": "正在等待语音...",
    "References: none": "引用：无",
    "Sensitive content detected": "检测到敏感内容",
    "Captured": "已捕获",
    "General": "常规",
    "Hotkeys": "快捷键",
    "Prompt": "提示词",
    "Clipboard": "剪贴板",
    "Output": "输出",
    "Privacy": "隐私",
    "Advanced": "高级",
    "Restore defaults": "恢复默认设置",
    "Export settings...": "导出设置...",
    "Import settings...": "导入设置...",
    "Settings exported": "设置已导出",
    "Settings imported": "设置已导入",
    "Export failed": "导出失败",
    "Import failed": "导入失败",
    "Save": "保存",
    "Cancel": "取消",
    "Start with Windows": "开机启动",
    "Theme": "主题",
    "System": "跟随系统",
    "Light": "浅色",
    "Dark": "深色",
    "Interface language": "界面语言",
    "English": "English",
    "Default input mode": "默认输入模式",
    "Hold to talk": "按住说话",
    "Toggle": "切换模式",
    "Overlay position": "浮层位置",
    "Bottom center": "底部居中",
    "Bottom right": "右下角",
    "Top center": "顶部居中",
    "Top right": "右上角",
    "Overlay opacity": "浮层透明度",
    "Feedback duration": "反馈显示时长",
    "Completion result duration": "完成结果显示时长",
    "Keep history": "历史保留时间",
    "Set history retention to 0 to remove sessions after the current day.": "设为 0 将在当天结束后清理会话。界面语言更改将在下次启动时生效。",
    "Toggle listening": "切换听取状态",
    "Start / finish and compose": "开始听取 / 结束并合成",
    "Finish and compose": "结束并合成",
    "Cancel session": "取消会话",
    "Pause / resume": "暂停 / 继续",
    "Delete last reference": "删除最近引用",
    "Ignore last capture": "忽略最近捕获",
    "Show / hide overlay": "显示 / 隐藏浮层",
    "Recopy last prompt": "重新复制最近提示词",
    "Ready": "待检测",
    "Available": "可用",
    "Conflict": "冲突",
    "Click, then press a shortcut": "点击后按下快捷键",
    "Click a field, then press the shortcut. Press Esc to cancel or Backspace/Delete to clear. Mouse side buttons are supported.": "点击输入框后直接按下快捷键。按 Esc 取消，按 Backspace/Delete 清空；支持鼠标侧键。",
    "Click a field, then press the shortcut. Press Esc to cancel or Backspace/Delete to clear. Toggle listening and Finish may share one shortcut.": "点击输入框后直接按下快捷键。按 Esc 取消，按 Backspace/Delete 清空；“开始听取 / 结束并合成”和“结束并合成”可以使用同一个快捷键。",
    "Use + between keys. Mouse side buttons are mouse4 and mouse5. Conflicts are checked against this configuration and Windows registrations.": "按键之间使用 +。鼠标侧键为 mouse4 和 mouse5；程序会检查配置内冲突及 Windows 全局占用。",
    "Provider": "提供方",
    "Aliyun Model Studio realtime (WebSocket)": "阿里云百炼实时识别（WebSocket）",
    "OpenAI-compatible transcription API": "OpenAI 兼容转写 API",
    "Custom ASR API": "自定义 ASR API",
    "Voice audio is sent only to the configured remote ASR provider.": "语音音频仅发送到当前配置的远程 ASR 提供方。",
    "Model name": "模型名称",
    "API base URL": "API 基础地址",
    "API key": "API 密钥",
    "Stored securely in Windows Credential Manager": "安全存储于 Windows 凭据管理器",
    "Language": "语言",
    "zh, en, or blank for auto": "zh、en，留空自动检测",
    "Sample rate": "采样率",
    "Input device": "输入设备",
    "Blank uses the Windows default": "留空使用 Windows 默认设备",
    "Voice activity detection": "语音活动检测",
    "Silence threshold": "静音阈值",
    "Silence duration": "静音切分时长",
    "Show streaming partials": "显示流式中间结果",
    "Partial interval": "中间结果间隔",
    "Restore punctuation": "恢复标点",
    "Hotwords": "热词",
    "Comma-separated words": "使用逗号分隔",
    "Aliyun vocabulary ID": "阿里云热词表 ID",
    "Optional vocabulary resource ID": "可选的热词资源 ID",
    "Semantic sentence detection": "语义断句",
    "Remove disfluencies": "过滤语气词",
    "Request timeout": "请求超时",
    "Custom headers (JSON)": "自定义请求头（JSON）",
    "Test with a WAV file": "使用音频文件测试",
    "Enable LLM composer": "启用 LLM 合成器",
    "OpenAI-compatible API": "OpenAI 兼容 API",
    "Ollama": "Ollama",
    "LM Studio": "LM Studio",
    "Custom HTTP endpoint": "自定义 HTTP 接口",
    "Disabled / rules only": "关闭 / 仅规则合成",
    "Base URL": "基础地址",
    "Model": "模型",
    "Temperature": "温度",
    "Max tokens": "最大 token 数",
    "Timeout": "超时",
    "System prompt": "系统提示词",
    "Resolve demonstratives": "启用指代消解",
    "Polish spoken language": "润色口语表达",
    "Preserve Chinese output": "保留中文输出",
    "Test composer connection": "测试合成器连接",
    "Target": "目标工具",
    "Generic Markdown": "通用 Markdown",
    "Custom": "自定义",
    "Template": "模板",
    "Variables: {{task}}, {{references}}, {{transcript}}, {{timestamp}}, {{source_app}}": "变量：{{task}}、{{references}}、{{transcript}}、{{timestamp}}、{{source_app}}",
    "Capture clipboard changes during a session": "会话中自动捕获剪贴板变化",
    "Capture plain text": "捕获纯文本",
    "Capture file paths": "捕获文件路径",
    "Convert HTML to plain text": "将 HTML 转为纯文本",
    "Capture URLs": "捕获网址",
    "Deduplicate content": "去除重复内容",
    "Show capture feedback": "显示捕获反馈",
    "Preserve clipboard before output": "输出后恢复原剪贴板",
    "Warn about sensitive content": "提示敏感内容",
    "Maximum capture length": "单次最大捕获长度",
    "Copy final prompt to clipboard": "将最终提示词复制到剪贴板",
    "Automatically paste into the source window": "自动粘贴到来源窗口",
    "Press Enter after automatic paste": "自动粘贴后按回车",
    "Confirm before automatic paste": "自动粘贴前确认",
    "Show prompt preview": "显示提示词预览",
    "Save completed sessions": "保存已完成会话",
    "Markdown export directory": "Markdown 导出目录",
    "Defaults to Documents\\VoiceContext": "默认保存到 Documents\\VoiceContext",
    "Keep local session metadata": "保留本地会话数据",
    "Save reference contents in history": "在历史中保存引用原文",
    "Automatically clean old history": "自动清理过期历史",
    "Detect likely secrets before capture": "检测可能的敏感信息",
    "Enable debug logs": "启用调试日志",
    "Clear all session history": "清空全部会话历史",
    "Local data": "本地数据",
    "API key storage": "API 密钥存储",
    "API keys are stored by Windows Credential Manager and excluded from config.json and session history.": "API 密钥由 Windows 凭据管理器保存，不会写入 config.json 或会话历史。",
    "Audio callback chunk": "音频回调分块",
    "Keep source audio": "保留原始音频",
    "Audio archive directory": "音频归档目录",
    "Log level": "日志级别",
    "Debug": "调试",
    "Info": "信息",
    "Warning": "警告",
    "Start minimized to tray": "启动后最小化到托盘",
    "Reset all settings except stored API keys?": "重置除已保存 API 密钥之外的全部设置？",
    "Invalid settings": "设置无效",
    "Clear history": "清空历史",
    "Permanently remove all locally saved sessions?": "永久删除所有本地会话？",
    "Session history was cleared.": "会话历史已清空。",
    "Choose test audio": "选择测试音频",
    "Audio files (*.wav *.mp3 *.m4a *.flac)": "音频文件 (*.wav *.mp3 *.m4a *.flac)",
    "WAV audio (*.wav)": "WAV 音频 (*.wav)",
    "Record 3s to test": "录音 3 秒测试",
    "Recording 3s...": "正在录音 3 秒...",
    "Testing...": "测试中...",
    "Default (Windows)": "默认设备（Windows）",
    "Skip LLM when no references captured": "无引用时跳过 LLM（直出转写）",
    "Search history (transcript, prompt, source app)...": "搜索历史记录（转写、提示词、来源应用）...",
    "VoiceContext Settings": "VoiceContext 设置",
    "VoiceContext generation failed": "VoiceContext 生成失败",
    "VoiceContext warning": "VoiceContext 警告",
    "The generated prompt is still available in VoiceContext.": "生成的提示词仍保存在 VoiceContext 中。",
    "Sensitive clipboard content": "剪贴板包含敏感内容",
    "Review [{id}] before sending it to a remote service.": "发送到远程服务前请检查 [{id}]。",
    "Prompt exported": "提示词已导出",
    "VoiceContext hotkey issue": "VoiceContext 快捷键问题",
    "VoiceContext error": "VoiceContext 错误",
    "Conflicts with another VoiceContext shortcut": "与另一个 VoiceContext 快捷键冲突",
    "Delete this reference? This action cannot be undone.": "确定删除此引用吗？该操作无法撤销。",
    "Finish or cancel the active voice session before testing the microphone.": "请先结束或取消当前语音会话，再测试麦克风。",
    "fun-asr-realtime, paraformer-realtime-v2, or qwen3-asr-flash-realtime": "fun-asr-realtime、paraformer-realtime-v2 或 qwen3-asr-flash-realtime",
    "Comma-separated words (used directly by qwen3-asr-flash-realtime)": "逗号分隔词表（qwen3-asr-flash-realtime 可直接生效）",
    "vocab-... (VocabularyService) or legacy v1 phrase ID": "vocab-...（百炼热词表 ID）或旧版 v1 词表 ID",
    "Reference prompt limit": "单条引用发送上限",
    "Unlimited (send full reference)": "不限制（发送完整引用）",
    "Aliyun Model Studio URLs auto-complete /compatible-mode/v1 and reuse the Aliyun ASR API key when left blank.": "阿里云百炼域名会自动补全 /compatible-mode/v1，API 密钥留空时自动复用百炼 ASR 密钥。",
    "Screenshot": "截图",
    "Copy code, errors, paths, URLs, or screenshots during a session.": "在会话中复制代码、错误、路径、网址或截图即可捕获。",
    "Capture screen region": "框选区域截图",
    "Capture clipboard images (screenshots)": "捕获剪贴板图片（截图）",
    "Use vision model for 2+ screenshots": "多张截图时启用视觉模型区分指代",
    "Image reference format": "图片引用展开格式",
    "Plain file path (Codex CLI / Claude Code)": "纯文件路径（Codex CLI / Claude Code）",
    "@file path (Cursor)": "@文件路径（Cursor）",
    "Markdown image link": "Markdown 图片语法",
    "Vision input was rejected by the configured LLM; fell back to text-only disambiguation.": "当前 LLM 不支持视觉输入，已自动降级为纯文本指代消解。",
}


_EN_FROM_ZH = {value: key for key, value in ZH_CN.items()}


def set_language(language: str) -> None:
    global _language
    _language = language


def tr(text: str) -> str:
    return ZH_CN.get(text, text) if _language == "zh_CN" else text


def _translate_bound_text(holder, prop_name: str, current: str) -> str | None:
    if not current:
        return None
    stored = holder.property(prop_name)
    if isinstance(stored, str) and stored and current in {stored, ZH_CN.get(stored, stored)}:
        source = stored
    elif current in ZH_CN or current in _EN_FROM_ZH:
        source = _EN_FROM_ZH.get(current, current)
        holder.setProperty(prop_name, source)
    else:
        return None
    return tr(source)


def translate_widget_tree(root: QWidget) -> None:
    title = _translate_bound_text(root, "_i18n_win_title", root.windowTitle())
    if title is not None:
        root.setWindowTitle(title)
    widgets = [root, *root.findChildren(QWidget)]
    for widget in widgets:
        if isinstance(widget, (QAbstractButton, QLabel)):
            translated = _translate_bound_text(widget, "_i18n_text", widget.text())
            if translated is not None:
                widget.setText(translated)
        if widget.toolTip():
            tip = _translate_bound_text(widget, "_i18n_tooltip", widget.toolTip())
            if tip is not None:
                widget.setToolTip(tip)
        if isinstance(widget, QComboBox):
            sources = widget.property("_i18n_combo_items")
            source_map = dict(sources) if isinstance(sources, dict) else {}
            for index in range(widget.count()):
                current_item = widget.itemText(index)
                stored_item = source_map.get(index)
                if stored_item and current_item in {stored_item, ZH_CN.get(stored_item, stored_item)}:
                    src = stored_item
                elif current_item in ZH_CN or current_item in _EN_FROM_ZH:
                    src = _EN_FROM_ZH.get(current_item, current_item)
                    source_map[index] = src
                else:
                    continue
                widget.setItemText(index, tr(src))
            if source_map:
                widget.setProperty("_i18n_combo_items", source_map)
        if isinstance(widget, QListWidget):
            sources = widget.property("_i18n_list_items")
            source_map = dict(sources) if isinstance(sources, dict) else {}
            for index in range(widget.count()):
                list_item = widget.item(index)
                current_item = list_item.text()
                stored_item = source_map.get(index)
                if stored_item and current_item in {stored_item, ZH_CN.get(stored_item, stored_item)}:
                    src = stored_item
                elif current_item in ZH_CN or current_item in _EN_FROM_ZH:
                    src = _EN_FROM_ZH.get(current_item, current_item)
                    source_map[index] = src
                else:
                    continue
                list_item.setText(tr(src))
            if source_map:
                widget.setProperty("_i18n_list_items", source_map)
        if isinstance(widget, (QLineEdit, QPlainTextEdit, QTextEdit)):
            placeholder = _translate_bound_text(
                widget, "_i18n_placeholder", widget.placeholderText()
            )
            if placeholder is not None:
                widget.setPlaceholderText(placeholder)
        if isinstance(widget, QTableWidget):
            sources = widget.property("_i18n_table_headers")
            source_map = dict(sources) if isinstance(sources, dict) else {}
            for column in range(widget.columnCount()):
                item = widget.horizontalHeaderItem(column)
                if not item:
                    continue
                current_header = item.text()
                stored_header = source_map.get(column)
                if stored_header and current_header in {
                    stored_header,
                    ZH_CN.get(stored_header, stored_header),
                }:
                    src = stored_header
                elif current_header in ZH_CN or current_header in _EN_FROM_ZH:
                    src = _EN_FROM_ZH.get(current_header, current_header)
                    source_map[column] = src
                else:
                    continue
                item.setText(tr(src))
            if source_map:
                widget.setProperty("_i18n_table_headers", source_map)
    for action in root.findChildren(QAction):
        act_text = _translate_bound_text(action, "_i18n_text", action.text())
        if act_text is not None:
            action.setText(act_text)
        act_tip = _translate_bound_text(action, "_i18n_tooltip", action.toolTip())
        if act_tip is not None:
            action.setToolTip(act_tip)
