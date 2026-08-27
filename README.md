# Hichip-Lan-Python

面向 HiChip 摄像头的纯 Python 局域网客户端和录像处理工具。它可以在不加载官方
应用(CamHipro)的情况下，直接登录同一 IPv4 局域网内的摄像头、查询 TF 卡
录像、下载原始 HXV 文件，并转换成带声音的 MP4。

> 本项目仅用于你拥有或明确获准管理的设备。不同厂商固件可能修改协议，不能保证
> 所有 HiChip 设备均兼容。

## 功能

- V2.2 用户名/密码登录及登录后二次会话密钥；
- F130/F141/F142 局域网握手、F1D0 分片、F1D1 ACK、重传和心跳；
- 查询指定月份的录像日期和指定日期的 TF 卡录像列表；
- 按录像编号或时间范围下载摄像头保存的完整 HXV 片段；
- 提取 HXV 中的 HEVC 视频和 8 kHz 单声道 G.711 A-law（PCMA）音频；
- 调用 FFmpeg 无损转封装视频，并将 PCMA 转为 AAC，输出带声音的 MP4；
- 基于灰度、连通区域和时间滞回的移动检测，不依赖画面颜色，适用于夜视画面；
- Windows PowerShell、Linux、macOS 和树莓派上的 Python 3.9+。

## 当前限制

- 只实现摄像头可直接访问时的 IPv4 局域网路径；不包含厂商云服务、NAT 穿透和中继。
- 时间范围用于选择与范围重叠的摄像头录像片段。摄像头仍会返回整个原始片段，工具
  不会在下载阶段对片段内部裁剪。
- HXV 转 MP4 需要系统安装 FFmpeg。
- 协议来自对特定设备和客户端的兼容性研究，其他固件可能使用不同命令或封装。

## 安装

先安装 Conda（Miniconda/Anaconda）或 [uv](https://docs.astral.sh/uv/)，然后在项目
根目录选择下面任意一种方式。

### 使用 Conda

Windows PowerShell：

```powershell
conda create --yes --prefix .\.conda-env python=3.11 pip
conda activate .\.conda-env
python -m pip install -r requirements.txt
```

Linux、macOS 或树莓派：

```bash
conda create --yes --prefix ./.conda-env python=3.11 pip
conda activate ./.conda-env
python -m pip install -r requirements.txt
```

以后再次进入项目时，只需重新激活环境：

```powershell
# Windows PowerShell
conda activate .\.conda-env
```

```bash
# Linux、macOS 或树莓派
conda activate ./.conda-env
```

### 使用 uv

Windows PowerShell：

```powershell
uv venv .venv --python 3.11
.\.venv\Scripts\Activate.ps1
uv pip install -r requirements.txt
```

Linux、macOS 或树莓派：

```bash
uv venv .venv --python 3.11
. .venv/bin/activate
uv pip install -r requirements.txt
```

以后再次进入项目时，Windows 执行 `.\.venv\Scripts\Activate.ps1`，Linux、macOS
或树莓派执行 `. .venv/bin/activate`。

`requirements.txt` 会安装协议包和移动检测依赖。如果只需要协议、登录、下载和
HXV转换，不需要移动检测，可以避免安装 NumPy/OpenCV：

```bash
# 已激活 Conda 环境
python -m pip install -e .
```

```bash
# 已激活 uv 创建的环境
uv pip install -e .
```

转换录像前确认 FFmpeg 可用：

```bash
ffmpeg -version
ffprobe -version
```

## 登录测试

设备 UID 通常可在机身标签或官方应用的设备信息中找到。密码不会作为命令行参数
传递；未设置环境变量时，程序会安全提示输入。

```bash
hichip-login --uid ABCD-123456-EFGHI --camera-ip 192.168.1.100
```

Windows 也可使用辅助脚本：

```powershell
.\scripts\run_login.ps1 `
  -Uid "ABCD-123456-EFGHI" `
  -CameraIp "192.168.1.100"
```

成功时会输出 `LOGIN_ACCEPTED`。不要把真实密码、UID或内网地址提交到公开仓库。

## 查询和下载 TF 卡录像

先只列出某天的录像：

```bash
hichip-download --uid ABCD-123456-EFGHI --camera-ip 192.168.1.100 \
  --date 2026-08-18 --list-only
```

下载与指定时间范围重叠的完整录像片段：

```bash
hichip-download --uid ABCD-123456-EFGHI --camera-ip 192.168.1.100 \
  --date 2026-08-18 --start 16:30:00 --end 17:00:00
```

也可以先查看列表中的零基编号，再下载指定记录：

```bash
hichip-download --uid ABCD-123456-EFGHI --camera-ip 192.168.1.100 \
  --date 2026-08-18 --index 0
```

默认保存到 `downloads/`，输出格式为摄像头原始 `.hxv`。已有文件默认不会覆盖，
确需覆盖时增加 `--overwrite`。

如需非交互运行，可临时设置密码环境变量：

```bash
export HICHIP_CAMERA_PASSWORD='your-camera-password'
hichip-download --uid ABCD-123456-EFGHI --camera-ip 192.168.1.100 \
  --date 2026-08-18 --list-only
unset HICHIP_CAMERA_PASSWORD
```

## HXV 转 MP4

```bash
hichip-convert downloads/20260818_163000.hxv downloads/20260818_163000.mp4
```

Windows PowerShell：

```powershell
.\scripts\convert_hxv.ps1 `
  -InputFile .\downloads\20260818_163000.hxv `
  -OutputFile .\downloads\20260818_163000.mp4
```

视频使用 FFmpeg `copy`，不会重新编码；PCMA 音频会转成 AAC。可使用
`--video-only` 忽略音频，或使用 `--keep-alaw output.alaw` 额外保留原始音频。

## 移动检测

检测器使用灰度变化、全局亮度补偿和连通区域，不靠颜色判断。建议提供一段相同机位
且无人移动的背景录像进行噪声标定：

```bash
hichip-motion input.mp4 --background empty-background.mp4 \
  --output motion_results/result.motion.json \
  --scores-csv motion_results/result.scores.csv
```

Windows PowerShell：

```powershell
.\scripts\detect_motion.ps1 `
  -InputFile .\input.mp4 `
  -BackgroundFile .\empty-background.mp4 `
  -OutputDirectory .\motion_results
```

摄像头时间水印、树叶或固定闪烁区域可以通过重复传入 `--exclude-roi x,y,w,h`
排除，坐标为 0 到 1 的归一化值。

## Python API

```python
from datetime import date
from pathlib import Path
from hichip import HiChipClient

with HiChipClient.connect(
    "ABCD-123456-EFGHI",
    "admin",
    "your-camera-password",
    camera_ip="192.168.1.100",
) as camera:
    records = camera.query_records(date(2026, 8, 18))
    if records:
        camera.download_record(records[0], Path("recording.hxv"))
```

生产代码不要把密码硬编码进源码，应从密钥存储或环境变量读取。

## 测试

```bash
python -m unittest discover -s tests -v
```

单元测试使用本地固定向量和模拟 UDP 摄像头，不需要连接真实设备。真机兼容性仍取决于
具体型号和固件。

更多协议和传输说明见 [docs/TRANSPORT.md](docs/TRANSPORT.md) 与
[docs/DOWNLOAD.md](docs/DOWNLOAD.md)。

## 项目结构

```text
hichip/               纯 Python 协议、加密、传输和摄像头客户端
scripts/              Windows PowerShell 辅助脚本
tests/                单元测试与模拟摄像头
probe_login.py        登录测试入口
download_records.py   TF 卡列表与下载入口
convert_hxv.py        HXV/HEVC/PCMA 到 MP4
detect_motion.py      昼夜通用的灰度移动检测
```
