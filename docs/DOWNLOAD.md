# TF 卡录像下载

当前纯 Python 客户端已经实现 V2.2 登录、登录后二次换钥、某日录像查询、
Channel 5 下载和 HXV 落盘。运行时不依赖 APK 或官方 `.so`。

先列出某天录像（不会下载）：

```powershell
.\scripts\run_download.ps1 -Uid "ABCD-123456-EFGHI" -CameraIp "192.168.1.100" `
  -Date 2026-08-18 -ListOnly
```

下载与指定时间范围重叠的完整录像片段：

```powershell
.\scripts\run_download.ps1 -Uid "ABCD-123456-EFGHI" -CameraIp "192.168.1.100" `
  -Date 2026-08-18 -Start 16:30:00 -End 17:00:00
```

先查看编号，再下载指定片段：

```powershell
.\scripts\run_download.ps1 -Uid "ABCD-123456-EFGHI" -CameraIp "192.168.1.100" `
  -Date 2026-08-18 -Index 0
```

默认输出到 `downloads`。已有同名文件默认不覆盖，确需覆盖时传入
`-Overwrite`。脚本安全提示输入摄像头密码，不把密码写入文件。

协议以录像片段的开始时间作为下载键，因此 `-Start/-End` 用来选择重叠片段，
摄像头返回完整片段，并不在片段内部裁剪。输出为摄像头原始 `.hxv`。

树莓派可直接使用 Python 入口：

```bash
export HICHIP_CAMERA_PASSWORD='摄像头密码'
python3 download_records.py --uid ABCD-123456-EFGHI \
  --camera-ip 192.168.1.100 --date 2026-08-18 --list-only
unset HICHIP_CAMERA_PASSWORD
```

## 转换为 MP4

当前转换器按 HXV 块结构提取 HEVC，并根据 HXV 视频时间戳推导平均帧率，随后调用
FFmpeg 无损转封装为 MP4：

```powershell
.\scripts\convert_hxv.ps1 -InputFile .\downloads\20260818_164948.hxv
```

也可以直接运行 Python：

```powershell
python convert_hxv.py input.hxv output.mp4
```

转换器会无损复制 HEVC 视频，并把 8 kHz 单声道 G.711 A-law（PCMA）音频编码
为 AAC 后一起写入 MP4。视频不重新编码，因此画质不变。使用 `-VideoOnly` 可生成
不含音频的旧式输出；`-KeepAlaw audio.alaw` 可额外保留提取的原始 PCMA 数据。
原始 HXV 仍应保留，因为其中含有逐帧时间戳和 `HXFI` 索引。
