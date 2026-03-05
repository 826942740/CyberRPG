# 背景/ - 天气系统背景图

## 用途

为前端天气系统提供 4 种场景背景图。通过 server.py 挂载为静态目录 `/bg/`，前端 `WeatherBg` 组件按天气状态切换显示。

## 文件列表

| 文件 | 天气 | 说明 |
|------|------|------|
| `clear.png` | 晴天 | ~1.8MB |
| `rain.png` | 雨天 | ~1.9MB |
| `storm.png` | 雷暴 | ~2.0MB |
| `snow.png` | 雪天 | ~2.1MB |

## 引用关系

- `server.py` 第 53 行: `BG_DIR = Path(__file__).parent / "背景"` → 挂载到 `/bg/`
- `cyber.html` 第 187-192 行: `WEATHER_BG` 对象映射天气名到 `/bg/*.png` 路径
- 天气循环顺序: `clear → rain → storm → snow`（每次行动自动切换）

## 替换指南

替换图片时保持相同文件名和 PNG 格式，建议分辨率 1920x1080+。前端 CSS 使用 `background-size: cover` 自适应，上方有渐变暗化遮罩层保证文字可读性。
