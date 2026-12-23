# MaaS Detect · 上游模型核验台

**简体中文** · [English](README.en.md)

MaaS Detect 帮助聚合平台和模型 API 采购方核对上游交付。它向待测接口和参考接口发送可比的真实请求，保存每次回答、用量与耗时，在本机对照模型行为、能力和 Token 计量。它可独立运行，无需访问供应商服务器或接入其他业务平台。

| 想核验什么 | 核验台怎么测 | 结果能说明什么 |
| --- | --- | --- |
| 模型替换、随机混入 | 对比相同题目的回答分布。支持纯文本和前五个候选 Token 的对数概率 `logprobs` | 与参考的差异、已知候选信号、参考集外行为。满足统计条件时展示混入比例估计及区间 |
| 能力下降 | 配对测试数学、代码、指令、长上下文检索、输出长度和高低推理档位 | 正确率、召回、截断、失败与样本覆盖。可按轮次追踪变化 |
| Token 用量异常 | 多档定长输入、可见输出重分词、回归及逐笔账单比对 | 区分固定开销和随长度增长的偏差，定位可复查的请求 |

**结论有边界。** 黑盒差异可用于复测和向上游核对。模型更新、路由、模板及采样参数也会影响结果。单次回答无法证明后端型号或量化精度。隐藏推理量无法从可见正文独立还原，重复扣费需要供应商账单。

## 1. 在本机启动

使用 Windows、Git、PowerShell 和 64 位 CPython 3.11。采样锁使用 Windows 的 `msvcrt`。网页界面为中文。首次安装需要联网下载依赖、题库和分词器，无需模型密钥。

```powershell
git clone https://github.com/nalalana/maas-detect.git
Set-Location maas-detect
py -3.11 -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py prepare.py
& $py lab.py plan
& $py lab.py serve
```

- 已配置 GitHub SSH 时可用 `git clone git@github.com:nalalana/maas-detect.git`。若 `python` 已指向 3.11，可用 `python -m venv .venv` 创建环境。
- 打开 [本地核验台](http://127.0.0.1:8765/) 或 [健康检查](http://127.0.0.1:8765/api/health)。服务校验主机名，请使用 `127.0.0.1`。端口被占用时运行 `& $py lab.py serve --port 8766` 并换用对应端口。
- 前台运行可用 Ctrl+C 停止。后续可双击 `打开核验台.cmd` 启动默认端口。另开 PowerShell 执行命令时，进入仓库并重设 `$py = ".\.venv\Scripts\python.exe"`。
- 新安装的记录为空。`plan` 在本地列出调用次数和预留费用，启动网页、浏览、验签和离线复算均不调用模型。

## 2. 连接上游

### 方式 A · 通过 AGICTO 快速验证

将专用限额密钥保存到 `private/agicto.key`，文件使用 UTF-8 单行纯文本，省略 `Bearer` 前缀。可以用 `notepad .\private\agicto.key` 编辑，确认文件名未附加 `.txt`。默认基地址为 `https://api.agicto.cn/v1`。

在网页点 **新建检测**，选方案和模型组合，核对请求量、预留费用后再确认。也可以用下面的命令。**这条命令会发起最多 28 次真实付费请求。**

```powershell
& $py lab.py quick --budget 0.13
```

网页发起的采样使用 AGICTO 预设。默认组合中 T、A 都请求 `gpt-4.1-nano`，B 请求 `gpt-4o-mini`。`tier` 组合中 T、A 请求 `gpt-4.1-mini`，B 请求 `gpt-4.1-nano`。同网关实验可衡量波动和测试检测器，无法提供独立的官方基准。

### 方式 B · 连接待测 MaaS 与独立参考

命令行支持 OpenAI 兼容接口。请求使用 `POST {url}/chat/completions`、`Authorization: Bearer …` 和 `stream: false`。客户端直连 HTTPS，禁用重定向。读取 `choices[0].message.content` 和 `usage`。计量核验需要上游返回用量字段。

1. 首次配置时把 [连接模板](examples/targets.example.json) 复制为 `private/targets.json`。将示例域名、模型 ID、分词器和预留单价换为实际值。
2. 在 `private/` 内分别创建 `target.key`、`reference.key` 和 `candidate.key`，每个文件保存对应的真实密钥。不同基地址使用不同密钥文件。
3. 用 `--custom` 读取配置。可在本地网页查看命令行产生的批次。

| 角色 | 选择方式 |
| --- | --- |
| T | 要核验的上游模型接口 |
| A | 同一声明型号的可信独立渠道，优先使用模型厂商官方 API |
| B | 怀疑被混入的备选型号，可选低价或旧版本 |
| R、D | R 用于推理或回显，D 用于 Dubias 专项。未覆盖的角色沿用 AGICTO 预设，涉及这些角色的任务会用到对应密钥 |

每个角色必须填写六项。`url` 是含版本路径的 HTTPS 基地址，如 `https://target.example.com/v1`，不附加 `/chat/completions`。`model` 是上游接受的型号。`key` 是密钥文件名，格式为 `[a-z0-9_-]+.key`。`input` 和 `output` 是每百万 Token 的人民币单价。`encoding` 可填 `o200k_base`、`qwen3` 或 `null`。`qwen3` 对应 Qwen3-30B-A3B-Instruct-2507，`null` 表示跳过独立分词。定长输入和上下文测试要求两路均为 `o200k_base`。

```powershell
& $py lab.py plan --custom
```

核对预估后按需运行其中一条。**以下命令均会付费**，预算数字可按实际单价调整。

```powershell
& $py lab.py quick --custom --budget 0.40
& $py lab.py fingerprint --custom --budget 0.11
```

自定义 `quick` 对比 T 与 A，`fingerprint` 对 T、A、B 各请求 72 次，无需 `logprobs`。混入比例估计会检查 T 与参考主机名分离、T 和 A 型号名相同、A/B 可区分及参考覆盖情况。主机名不同仍需人工核实底层供应链是否独立。

## 3. 选择检测方案

| 目标 | 操作 |
| --- | --- |
| 专项核验 | `lab.py meter` 测输入，`echo` 测回显，`context` 测长文本，`capacity` 测综合能力，`reason` 配对比较推理档位。采样均会付费 |
| 无概率接口 | 直接用 `fingerprint --custom`。如需复用内置纯文本参考，先付费运行 `lab.py fingerprint --preset tier --budget 0.11`，再用 `livecheck.py plain plan --n 72 --custom` 预览 T 的抽检 |
| 有候选概率的接口 | 用 `trial.py calibrate --custom` 采集 A/B 的 144 条参考，再用 `trial.py monitor --ref <参考批次号> --custom` 抽检 T 的 20 条响应。两步均付费，要求支持 `logprobs` 和 `top_logprobs=5` |
| 检验低比例混入的检出能力 | 在“概率盲测”完成内置参考采样与完整盲测，分别为 144 和 1,160 次付费请求。`livecheck.py lottery plan --n 300 --rate 0.01` 预览已知概率的随机路由实验。`watch` 用于抽检真实 T。实验设定的比例与上游实际混入率须分开解读 |
| 分时抽检和复测 | `lab.py` 可追加 `--rounds 3 --interval 60`，按分钟间隔加随机浮动。`lab.py retest --parent <批次号> --seq 1 --unchanged` 会再次付费请求。自定义渠道复测需追加 `--custom` |

`livecheck.py` 的 `plan` 不发请求，换成 `start` 并指定 `--budget` 会采样。`lab.py` 采样的 `--budget` 以人民币计，覆盖本次命令所有轮次，上限 2 元。预留超过上限的方案会停止发送，可先选择更小的专项。内置价格用于本地预留，供应商实际计费可能有差异。请在上游账户设置消费上限。

## 4. 复用实测问答

```powershell
& $py lab.py verify
& $py vault.py audit
& $py recheck.py
& $py -m pytest -q
```

- `results/` 保留请求、响应、用量、错误和本地签名。网页“请求明细”可查看原始记录及同参问答。“离线复算”不重新采样。测试套件在缺少相应实测批次时会跳过依赖这些记录的检查。
- 有已封存批次后，用 `& $py vault.py backup` 将它们打包到 `backups/` 并解压复验。独立保存 `lab.py verify` 输出的公钥。在另一台已安装依赖的机器上运行 `recheck.py --archive <备份路径> --public-key <原机公钥>`。请使用多批次备份，网页单批次导出的 ZIP 结构不同。
- 本地 Ed25519 签名与哈希链用于发现记录改动。保管好 `private/signing.key`，勿与 API 密钥或备份一同公开。签名无法证明供应商内部实际路由。`private/`、`results/`、`backups/`、模型和运行缓存均被 Git 忽略。
- 如有真实逐笔账单，运行 `& $py lab.py bill --csv .\private\bill.csv`。UTF-8 CSV 表头需包含 `request_id,line_id,amount,input_tokens,output_tokens`。一行对应一个唯一明细 ID。

## 开源来源与许可

[prepare.py](prepare.py) 固定下载 [Dubias](https://github.com/Ikaleio/dubias)、[RULER](https://github.com/NVIDIA/RULER)、[GSM8K](https://github.com/openai/grade-school-math) 和 [HumanEval](https://github.com/openai/human-eval) 的提交版本，并校验 [tiktoken](https://github.com/openai/tiktoken) 和 [Tokenizers](https://github.com/huggingface/tokenizers) 使用的分词文件。[OpenCompass 评分源码](https://github.com/open-compass/opencompass/blob/3e0ab04f6da1dffe677b65484cacffdee9991f9e/opencompass/datasets/gsm8k.py) 附带 [Apache-2.0 许可](vendor/opencompass/LICENSE)。本项目自有代码采用 [MIT 许可](LICENSE)，第三方代码、数据和模型文件遵循各自许可。
