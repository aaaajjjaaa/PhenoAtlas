# Linux 服务器准备与验收

[返回首页](../README.md) · [Windows 端连接](SSH.md)

本页给有部署权限的管理员使用。已有兼容环境时直接使用管理员提供的路径，避免覆盖共享脚本。普通用户只需准备获准使用的 SSH 账号。仓库随附评测脚本，**不包含 PhenoTagger 推理服务、模型权重、受限词表、真实病例或 GSC+ 金标**。

## 最小目录

在 GitHub 的 Code 页面下载源代码或在服务器上克隆本仓库。Windows 程序 ZIP 也包含 `server` 子目录。以下命令在 Linux 仓库根目录执行，示例选择当前账号下一个尚不存在的新目录。若已存在，请先检查，勿覆盖。

~~~bash
umask 077
mkdir "$HOME/phenoatlas" &&
mkdir -p "$HOME/phenoatlas/evalwatch/raw" "$HOME/phenoatlas/out/phenox_jobs" &&
cp server/evalwatch/{phenox_job,evalwatch}.py "$HOME/phenoatlas/evalwatch/"
cd "$HOME/phenoatlas/evalwatch"
python3 --version
python3 phenox_job.py --help
python3 evalwatch.py --help
~~~

客户端「远程项目目录」填 `~/phenoatlas`。建议使用 Linux、Bash、Python 3.10+、UTF-8 与 OpenSSH，确保非交互 SSH 也能找到 Python。每位使用者应有独立账号和写入任务目录的权限。不要把模型或评测目录设置为所有用户可写。

~~~text
~/phenoatlas/
├── evalwatch/
│   ├── phenox_job.py
│   ├── evalwatch.py
│   ├── pheno_api.txt               可选，仅放受信任的服务基址
│   └── raw/
│       ├── alt_hpoid.json          HPO 归一映射
│       ├── lable.vocab             子树词表，文件名按程序拼写
│       ├── evaluate_official.py    可选，来自可信来源
│       ├── gold_dev.tsv            GSC+ 开发集
│       └── gold_test.tsv           GSC+ 测试集
├── models/
│   ├── qwen/
│   └── r1/
└── out/phenox_jobs/                每次运行新建 atlas_ 开头的目录
~~~

## 先验证评分脚本，不启动任何模型

在上述 evalwatch 目录使用纯合成输入自检。即使没有推理服务也可跑这一步。

~~~bash
work=$(mktemp -d)
printf '%s\n' '{"doc_id":"DEMO","text":"Fever.","entities":[{"text":"Fever","start":0,"end":5,"hpo":"HP:0001945"}]}' > "$work/gold.jsonl"
cp "$work/gold.jsonl" "$work/pred.jsonl"
python3 evalwatch.py all --gold "$work/gold.jsonl" --pred "$work/pred.jsonl" --data "$work" --json-out "$work/summary.json"
cat "$work/summary.json"
~~~

无词表时预期出现提示，1 篇、1 个预测、1 个金标，严格 F1 为 1。这里只检查文件与计算流程。正式评测时在 raw 下安装匹配版本的授权资源。`alt_hpoid.json` 应把输入编号映射到标准编号，含应保留编号的自身映射。词表每行一个可用编号。若映射表存在但编号不在表中，会按规则过滤。缺表时随附脚本直接比较原编号，缺词表时不做子树过滤。没有完整资源时以自检为限。可选官方脚本会在服务器上作为 Python 代码加载，请先审核来源与权限。

## PhenoTagger 路线

`phenox_job.py` 通过 HTTP 调用已有的 PhenoTagger 兼容服务。它不会安装或自动拉起模型。推理服务应部署在受保护环境内。默认基址 `http://127.0.0.1:18000` 指向 **Linux 服务器自身**，和 Windows 客户端填写的 SSH 端口无关。

可通过非交互 SSH 会话中的 `PHENO_API` 变量设置基址，或在 `evalwatch/pheno_api.txt` 写一行基址（不要加 `/extract`、账号、口令或查询参数）。环境变量优先。跨机时仅使用获准且有传输保护的服务。若管理员使用不同接口，需先按下列协议适配。

~~~bash
api=http://127.0.0.1:18000
curl -fsS -X POST "$api/extract" -H 'Content-Type: application/json' \
  -d '{"text":"Fever.","model_type":"bioformer","only_longest":true,"abbr_recog":true,"threshold":0.95}'
~~~

把 api 换成实际基址。预期响应结构如下，具体结果由服务决定。

~~~json
{"success":true,"entities":[{"start":0,"end":5,"text":"Fever","hpo_id":"HP:0001945"}]}
~~~

位置从 0 开始，end 不含结束字符。服务需要返回 `hpo_id`，缺少 HP 编号的条目不会进入此路线的 HPO 输出。随附脚本每 9000 字符切分。客户端通过 SSH 提交 JSONL，读取 `pred.jsonl` 和 `result.json` 或 `summary.json`。服务不可用时应看到任务失败提示。若只需要 GSC+ 预测复评，不需要该接口。

## 可选的 Qwen 和 R1 路线

在独立环境安装与可用驱动相符的 [PyTorch](https://pytorch.org/get-started/locally/)，再安装 Transformers、Accelerate 和相应分词器依赖。以已获许可的本地模型目录为准。

~~~bash
cd "$HOME/phenoatlas"
python3 -m venv .venv
source .venv/bin/activate
# 先按 PyTorch 官方指引为本机安装合适的版本
python -m pip install 'transformers>=4.45,<5' accelerate sentencepiece
python -c 'import torch,transformers,accelerate; print(torch.__version__,torch.cuda.is_available())'
which python
~~~

把 `which python` 返回值填到「R1 / Qwen Python 路径」。将包含 config、tokenizer、聊天模板和权重分片的本地目录分别填入客户端。默认使用 `models/qwen` 和 `models/r1`。脚本按本地文件加载，不会代为下载。自动模式需要 `nvidia-smi`，按空闲显存选卡，低于 16800 MiB 时停止。CPU 模式要求可用内存不少于 40 GiB。通过门槛不保证加载成功，请服从服务器的资源管理规则。

R1 和 CPU 使用客户端在本次任务目录生成的脚本副本，依赖随附脚本的结构。若出现「服务器脚本已变化」，先核对双方版本。Qwen/R1 只生成表型词串及位置，不是云端 DeepSeek，不自动完成 HPO 编号分类。

## 上线前

- 管理员可使用 `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` 核对相应算法的主机公钥指纹，通过可信渠道告知用户。不要分发主机私钥。允许自助配置时，需要账号具备密码登录和写入自己 authorized_keys 的权限。仅允许公钥的集群应由管理员先行登记。
- 分别验证普通 SSH、脚本帮助、纯文件复评、合成文本抽取、带标注复评。各模型独立验收。
- 任务文件和日志可能含原文及路径，不会在客户端取回结果后自动删除。请按所在机构的权限、配额和保留期限管理。不要将运行目录提交到 GitHub。
