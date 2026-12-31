# PhenoX 服务器连接与 SSH 密钥

[返回首页](../README.md) · [服务器管理员部署说明](SERVER.md)

适用于管理员已开通 Linux SSH 账号的用户。只做 Extractor 或本地试跑时可以跳过本页。下面的 `compute.example.org`、`researcher` 等都是演示值，必须换成管理员给你的信息。所有密码都在本机提示框中输入，不写入命令。

## 1　连接前向管理员核实

- 登录地址、SSH 端口、本人 SSH 用户名，当前网络是否需要校园网或指定 VPN。
- 首次登录使用的服务器密码，是否允许写入个人公钥。若单位只允许密钥登录，请让管理员预先登记你的公钥。
- **服务器主机密钥的算法和 SHA256 指纹**，从可信的独立渠道获取。用它确认连到的机器是否正确。它与稍后生成的个人密钥用途不同。
- 服务器上包含 `evalwatch` 文件夹的项目根目录、评测 Python 命令、运行大模型的 Python 路径。按需询问模型目录和 GSC+ 金标路径。部分用户只能登录，不能运行 GPU 任务。

## 2　在 Windows 开启 SSH 客户端

在开始菜单打开 Windows PowerShell，执行下列命令。这里只需客户端，电脑不需要安装 SSH 服务器。

~~~powershell
Get-Command ssh.exe, ssh-keygen.exe
ssh.exe -V
~~~

如果提示找不到命令，在 Windows 设置搜索「可选功能」，查看或添加「OpenSSH 客户端」，装好后重新打开 PowerShell。受管理设备可以请管理员安装。Windows Terminal 为可选组件。

## 3　首次核验服务器身份

先接通指定网络。在同一个 PowerShell 窗口逐行执行。前三条会等待输入，输入完成按 Enter。主机名只填域名或 IPv4 地址，端口只填数字。

~~~powershell
$ServerName = Read-Host '服务器地址'
$SshPort = [int](Read-Host 'SSH 端口')
$LoginName = Read-Host 'SSH 用户名'
Test-NetConnection -ComputerName $ServerName -Port $SshPort
~~~

看 `TcpTestSucceeded`。结果为 `False` 时先确认网络、端口和访问权限。即使 Ping 失败，只要 TCP 测试成功也可继续。

~~~powershell
ssh.exe -p $SshPort -o StrictHostKeyChecking=ask -o PreferredAuthentications=none "$LoginName@$ServerName" true
~~~

1. 首次连接可能出现 `The authenticity of host ... can't be established`，下面显示算法及 `SHA256:...`。逐字符比对管理员提供的同一算法的指纹。完全相符才输入英文 `yes` 并回车。若不一致或没有可信指纹，输入 `no` 并联系管理员。
2. 看到 `Permanently added ... to the list of known hosts` 表示主机身份已记录。此处特意禁用了账号认证，所以随后出现 **Permission denied** 属正常现象，本步骤不输入密码。已登记过相同地址和端口的用户可能直接看到该提示。
3. 如需确认已登记，使用下面的命令。默认记录在 `%USERPROFILE%\.ssh\known_hosts`。后续应用只接受已信任的主机，不会自动接受陌生指纹。IP、域名及不同端口可能对应不同记录。

~~~powershell
$Lookup = if ($SshPort -eq 22) { $ServerName } else { "[$ServerName]:$SshPort" }
ssh-keygen.exe -F $Lookup
~~~

若报 `REMOTE HOST IDENTIFICATION HAS CHANGED`，停止连接，向管理员确认服务器是否更换。不要关闭严格校验或直接清空整个 known_hosts。

## 4　填写 PhenoAtlas 设置

启动程序，注册或登录本机账号，打开右上角 **设置 → PhenoX 服务器与 SSH**。配置项可能需要向下滚动才能看到。

| 界面字段 | 怎么填 | 注意事项 |
|---|---|---|
| 连接方式 | 自用电脑优先选「自动」 | 若管理员禁止登记新密钥，选「每次输入密码」或使用获准的现有密钥 |
| 服务器地址 | 例如 `compute.example.org` | 和核验指纹时一致，不加 `https://`、用户名、端口或斜杠 |
| SSH 端口 | 默认 22，实际以管理员为准 | 不填网页端口或模型 API 端口 |
| SSH 用户 | 例如 `researcher` | 只填 Linux 账号，区分大小写 |
| 评测 Python 命令 | `python3` 或 `/opt/atlas/bin/python` | 需要能在非交互 SSH 会话中直接执行，不填激活环境的命令 |
| R1 / Qwen Python 路径 | 如 `~/phenoatlas/.venv/bin/python` | 填服务器端解释器文件，运行 7B 模型时要装好模型依赖。仅用 PhenoTagger 可保留默认 |
| 远程项目目录 | 如 `~/phenoatlas` | 若脚本位于 `~/phenoatlas/evalwatch/phenox_job.py`，填上一级 `~/phenoatlas`，不重复写 evalwatch |
| 私钥路径 | **首次自动生成请留空** | 已有密钥则填 Windows 现有私钥文件的绝对路径，不加引号，不选 .pub 文件或目录 |
| 识别阈值 | 初次可用 0.95 | 范围 0–1，供 PhenoTagger 使用 |
| 并行数 | 初次可填 1，默认 4 | 允许 1–64，实际调度取决于脚本。随附示例脚本按篇顺序执行 |
| Qwen / R1 模型目录 | 可留空 | 默认是项目目录下的 `models/qwen` 或 `models/r1`，可以分别改为管理员给的模型目录 |
| GSC+ dev / test 金标路径 | 仅做 GSC+ 时需要 | 留空时分别使用 `evalwatch/raw/gold_dev.tsv` 和 `evalwatch/raw/gold_test.tsv`，可改为其他服务器文件路径 |

远端路径使用 Linux 正斜杠，以 `/` 或 `~/` 开头，不含空格、引号和 shell 变量。运行模型的解释器与评测解释器可以不同。**点底部「保存设置」后再重新打开设置**。测试连接和打开终端都会读取已保存的参数。

## 5　第一次输入服务器密码

1. 打开「设置 → PhenoX 服务器与 SSH → 测试连接」。也可从首页 PhenoX 点击「打开服务器终端」。第一次建议先测试连接。
2. 弹出「连接 PhenoX 服务器」后，核对显示的 `用户名@主机`。在「服务器密码」栏输入管理员给这个 Linux 账号设置的密码，点「继续」。这里不要填 PhenoAtlas 本机密码、DeepSeek Key 或私钥口令。取消会停止本次操作。
3. 自动模式先验证 SSH 密码。验证通过后，程序调用 Windows 的 `ssh-keygen` 在本机生成 Ed25519 密钥对，只把公钥追加到该账号的 `~/.ssh/authorized_keys`，再用私钥验证一次。应用不将服务器密码写入配置文件。多次连接过程中会通过临时子进程环境将密码提供给 OpenSSH。
4. 成功时会提示已配置本机 SSH 私钥。若提示「本次使用密码连接」，说明免密配置没有完成。检查服务端是否允许公钥、家目录是否可写、本机密钥文件权限，再把连接方式改回自动并保存重试。
5. 再点一次「测试连接」。显示「连接成功（私钥认证）」并且没有密码框，才表示免密可用。程序重启后再测一次。若总出现密码框，看下面的排查表。

| 文件 | 位置与作用 |
|---|---|
| 私钥 | `%APPDATA%\PhenoAtlas\ssh\atlas_ed25519`，留在本机。自动生成的密钥不设口令，依靠 Windows 文件权限保护，不可转发 |
| 公钥 | 同目录 `atlas_ed25519.pub`，可交给管理员登记 |
| 远端授权 | 当前 Linux 用户的 `~/.ssh/authorized_keys`，保存公钥 |
| 连接设置 | `%APPDATA%\PhenoAtlas\server.json`，可能包含内网信息，禁止提交仓库 |
| 主机身份 | Windows 用户的 `.ssh\known_hosts`，用于确认服务器身份 |

使用自定义数据目录时，以上 PhenoAtlas 路径以设置页面显示的目录为准。应用默认使用一套本机密钥。换服务器或换 Linux 账号需要重新获得授权。只在独占且可信的设备上使用自动模式。

### 两种其他登录方式

- **已有私钥**　先让管理员确认对应公钥已登记。将私钥文件的绝对路径填入「私钥路径」，保持自动模式，保存再测试。应用使用 OpenSSH 批处理模式，不会弹出私钥口令输入框。需要口令的密钥须先按单位规定加载到 ssh-agent，或联系管理员安排可用的认证方式。不要移除现有私钥口令来排错。
- **每次输入密码**　保存该方式后，测试连接、打开终端或启动独立任务时按提示输入 SSH 密码。此选项不会撤销以前已登记的公钥。需要多因素挑战、网页单点登录、交互式跳板的环境，单次密码弹窗可能无法完成认证，请向管理员申请适配的 OpenSSH 登录方案。

## 6　确认登录和运行环境

点击 PhenoX 的「打开服务器终端」。Windows Terminal 可用时尝试开 PowerShell 标签页，其他情况使用独立 PowerShell 窗口。等远端出现 shell 提示符后再运行下列 **Linux 命令**。若提示符仍是本机 `PS C:\...>`，先看错误信息。

~~~bash
whoami
pwd
ls -l evalwatch/phenox_job.py evalwatch/evalwatch.py
python3 --version
test -w . && echo 'project writable'
~~~

如管理员指定了不同的 Python，请使用设置中对应的路径。登录 shell 的初始化文件可能切换目录，必要时手动进入正确项目目录。输入 `exit` 退出远端。若仍留在本地 PowerShell，可再输入一次 `exit`。

回到首页，在 PhenoX 点「载入示例」，选择 `phenox_job · 抽取与报告` 和 `PhenoTagger · bioformer`，点「开始检测」。核对终端中成功篇数和预测文件。再用带标注的样例选择 `evalwatch · 抽取与评测`，检查「完整终端输出」中的原始计数和评分。运行中请勿关掉终端。若 SSH 成功但模型失败，请检查[服务端组件](SERVER.md)。

## 故障排查

| 表现 | 检查方法 |
|---|---|
| 超时、连接被拒、无法解析域名 | 先重新跑第 3 步的 TCP 测试。核对网络、地址、端口、VPN 和服务器开放范围 |
| Host key verification failed | 用同一 Windows 用户、同一地址及端口执行第 3 步，核验主机身份 |
| 登录本机成功，SSH 密码验证失败 | 重新确认 Linux 用户名、键盘布局和密码，询问是否仅允许公钥登录。避免反复重试导致账号锁定 |
| 公钥登录失败或一直要求密码 | 确认不是「每次输入密码」。核对私钥路径、登记的公钥、账号和远端权限。Linux 通常要求 .ssh 为 700、authorized_keys 为 600，修改权限前请与管理员确认 |
| 找不到 ssh 或 ssh-keygen | 重新检查 Windows OpenSSH 客户端，安装后关闭并重新打开程序 |
| 终端报 No such file or directory | 检查远程项目目录是否多写了一层 evalwatch，Python 是否指向真实可执行文件，权重目录是否存在 |
| 无法加载模型或内存不足 | 先试 PhenoTagger，确认基础流程正常。再检查大模型独立环境和显存，避免占用其他用户资源 |
| 日志显示脚本失败 | 保留错误类型和失败步骤，先脱敏账号、路径、文献和密钥再反馈。不要上传原始日志 |

## 撤销和迁移

换电脑建议在新设备重新配置。旧设备停用前，可在旧电脑执行 `ssh-keygen.exe -lf "$env:APPDATA\PhenoAtlas\ssh\atlas_ed25519.pub"`，向管理员提供公钥指纹，请其仅撤销这台设备对应的授权，保留其他登录方式。仅删除本地私钥无法撤销已复制出去的凭据。密钥丢失时立即联系管理员。
