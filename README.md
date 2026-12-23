# AI Client Mascot Icons

[![License: MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-red.svg)](LICENSE)

奶蛙风 AI 与开发客户端图标合集。16 款应用图标共享温暖的黄色小生物视觉风格，针对 macOS Dock 进行统一的视觉大小校准。

A collection of 16 mascot-style replacement icons for AI and developer clients. Each design is available as a transparent 1024 × 1024 PNG and a multi-resolution macOS ICNS.

![All 16 mascot icons, labeled](preview.png)

## Download / 下载

[Download the full repository as a ZIP](https://github.com/Miyalizi/ai-client-mascot-icons/archive/refs/heads/main.zip) or choose individual files below.

| Client / 客户端 | PNG | ICNS |
| --- | --- | --- |
| VS Code | [PNG](png/vscode.png) | [ICNS](icns/vscode.icns) |
| Cherry Studio | [PNG](png/cherry-studio.png) | [ICNS](icns/cherry-studio.icns) |
| OpenCode | [PNG](png/opencode.png) | [ICNS](icns/opencode.icns) |
| DeepSeek Harness | [PNG](png/deepseek-harness.png) | [ICNS](icns/deepseek-harness.icns) |
| ZCode | [PNG](png/zcode.png) | [ICNS](icns/zcode.icns) |
| Antigravity | [PNG](png/antigravity.png) | [ICNS](icns/antigravity.icns) |
| Gemini | [PNG](png/gemini.png) | [ICNS](icns/gemini.icns) |
| ChatGPT | [PNG](png/chatgpt.png) | [ICNS](icns/chatgpt.icns) |
| Kimi | [PNG](png/kimi.png) | [ICNS](icns/kimi.icns) |
| Kimi Code | [PNG](png/kimi-code.png) | [ICNS](icns/kimi-code.icns) |
| MiniMax Code | [PNG](png/minimax-code.png) | [ICNS](icns/minimax-code.icns) |
| WorkBuddy AI | [PNG](png/workbuddy-ai.png) | [ICNS](icns/workbuddy-ai.icns) |
| WorkBuddy | [PNG](png/workbuddy.png) | [ICNS](icns/workbuddy.icns) |
| T3 Code | [PNG](png/t3-code.png) | [ICNS](icns/t3-code.icns) |
| Notion | [PNG](png/notion.png) | [ICNS](icns/notion.icns) |
| Open Design | [PNG](png/open-design.png) | [ICNS](icns/open-design.icns) |

The two WorkBuddy applications share the same mascot design. 两套 WorkBuddy 采用同款图案。

## Install on macOS / 安装

1. Select the application in Finder and open Get Info (`⌘I`).
2. Copy the PNG image, select the small application icon at the upper left of the Get Info window, and paste (`⌘V`). You can also try dragging the ICNS to the icon area.

应用更新可能覆盖自定义图标，需要重新设置。

## Source artwork / 源素材

The AI-assisted raster source artwork used to produce the published icons is in [`sources/`](sources/). The visual-sizing and ICNS conversion script is in [`scripts/build_icons.py`](scripts/build_icons.py).

```sh
python3 -m pip install -r requirements.txt
python3 scripts/build_icons.py
```

All subjects are resized proportionally from their transparent source raster, using silhouette area and extent to balance visual weight across a single macOS Dock.

These are unofficial replacement designs. Application names and third-party marks are used to identify their intended applications. The license covers the rights held by Miyalizi in the custom artwork and repository material. Third-party trademark rights belong to their respective owners.

## License

Licensed under the [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE) ([the-shop/mitnc](https://github.com/the-shop/mitnc)).

This is a source-available license with the Anthropic exclusions defined in the license text.
