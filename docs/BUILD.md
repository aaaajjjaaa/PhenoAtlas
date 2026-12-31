# Windows 源码运行、测试与打包

[返回首页](../README.md) · [Linux 端](SERVER.md)

推荐 Windows 10/11 x64、Python 3.12 x64、Git 和 PowerShell。以下在 PowerShell 执行。源码只从自己信任的版本取得。普通用户直接下载 Release，无需安装开发依赖。

~~~powershell
git clone https://github.com/aaaajjjaaa/PhenoAtlas.git
Set-Location PhenoAtlas
py -3.12 -m venv .venv
$Python = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $Python -m pip install -r requirements.txt
& $Python -m pip check
& $Python service.py
~~~

源码运行和安装包默认共享同一 Windows 数据目录。需要独立试用时，先用 `$env:ATLAS_DATA = Join-Path $env:LOCALAPPDATA 'PhenoAtlas-Development'` 指定隔离目录，再启动。不要用源码仓库当数据目录。

## 检查与生成

~~~powershell
& $Python test_offline.py -v
& $Python -m pip install playwright
& $Python test_ui.py
.\build.ps1
& $Python test_ui.py --exe
& $Python package.py
~~~

- 离线测试需要 Windows OpenSSH 客户端。测试生成临时密钥，对 SSH 通信使用模拟，不连接远程主机。评测自检使用本机回环地址提供的模拟响应。
- 界面测试需要本机 Edge，在独立 qa 目录运行，使用临时凭据与合成示例。测试时请不要配置真实服务。线上 API、实际 SSH 登录、GPU 和数据库需另行集成验证。
- build.ps1 生成图标并调用 PyInstaller 的 onedir 模式，输出在 dist/PhenoAtlas。重建会更新该打包目录，勿在此存放数据。若组织限制 PowerShell 脚本，请按本机安全策略审核签名后运行。
- package.py 将新构建的程序、说明和两份服务器脚本写入 release 目录，并输出 SHA-256 校验文件。打包前应使用干净工作区，核对本次文件清单和依赖许可。不要发布整个开发目录。
- service.py 提供本地接口，web 为前端，datasets.py 分流格式，contest.py 处理病历竞赛，remote.py 与 terminal.py 负责 SSH 和终端，vault.py 使用 Windows DPAPI，server/evalwatch 为 Linux 任务脚本。
