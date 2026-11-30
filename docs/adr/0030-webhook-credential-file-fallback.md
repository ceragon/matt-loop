---
status: accepted
---

# webhook 凭据文件回退：自包含安装与路由配置边界

## 背景

#171 要求 loop skill 自包含：新调用方装好 herdr、把 `loop/` 放到位、配好自己的
routine 或 instructions，首次派发就能成功，不要求手写包装脚本，也不往 routine 里塞
机器路径。Q1 的验收线由此从原「一条命令」放宽（措辞见下节）。

webhook 唤醒（Grok Bot 等云端调用方）目前只认进程环境变量
`LOOP_WEBHOOK_URL`／`LOOP_WEBHOOK_SECRET`。但这类调用方的运行环境变量极简，通常
没有 `LOOP_*`；若要求调用方先改宿主环境再启动，等于把机器配置写回 routine 或包装
脚本，违背 Q4／Q7。需要一条不依赖 shell 导出、也无需 loop 自建配置的落地方式。

## Q1 措辞放宽

原验收线「一条命令」放宽为：「装 herdr ＋一次引导 ＋ 配好 routine/instructions →
首次派发成功」。一次引导允许调用方 agent 探测、呈报、获批准后自己执行安装步骤，
不要求全部压在一条命令里。

## 决定

1. **文件回退位置**：环境变量不齐全时读 `Path(__file__).resolve().parent.parent /
   "webhook.env"`，即 `scripts/` 同级、部署单元 `loop/` 目录下的 `webhook.env`。
   由脚本自身位置推导，不依赖 cwd；调用方把 `loop/` 整个放到位，文件自然跟随。
2. **整组回退，不混搭**：进程环境变量两键齐全就整组用环境变量；否则整组取文件；
   文件缺任一键即视为未配置（off）。不会出现 URL 来自环境变量、secret 来自文件的
   键级混搭。空串按「未设」处理（沿用回退引入前 `if not url or not secret` 的
   truthiness 语义），env 任一键为空串时同样整组回退到文件。
3. **文件格式**：识别裸 `KEY=VALUE`，兼容 `export ` 前缀与成对单/双引号；忽略空行
   与 `#` 注释行；无法识别的行忽略且不回显内容；只取 `LOOP_WEBHOOK_URL` 与
   `LOOP_WEBHOOK_SECRET` 两键。**不写入 os.environ**（避免子进程继承 secret）。
4. **失败静默**：文件缺失、不可读、解码失败、缺键，都与今天「未配置」一致——静默
   off。不新增 error kind、不新增 result 键、不校验文件权限、不自动创建文件。
5. **可注入**：文件路径是 `Deps.webhook_env_path`，测试不碰真实文件系统；默认实现
   在调用时才解析。仅用标准库；版本门仍先于任何新逻辑。
6. **对 ADR-0009 的范围澄清**：ADR-0009 Considered Options 的「loop 自建配置文件」
   （Q4 C 被否）只管**路由类配置**——target、space、launch 等调用参数仍由调用方每轮
   显式传入，loop 不自建也不读取这类配置文件。本决定的 `webhook.env` 不是 loop 自建
   的配置文件，而是调用方放置的部署凭据；loop 只读不写、不创建、不校验，职责边界不变。
7. **部署侧**：`.gitignore` 收录 `webhook.env`（避免已跟踪后才被 CI 发现）；示例文件
   与引导清单说明「放在 `scripts/` 同级，脚本自己读」，README 引导清单补三步。
   文档同步：`loop/REFERENCE.md` 的「可选 webhook」句改为「env 齐全用 env、否则整组
   回退文件」；`GLOSSARY.md` 的「分发脚本」词条仍写「env 配置、默认关」，受 #171 spec
   「明确不动 GLOSSARY.md」约束本轮不同步，留待后续单独处理。

## 与 ADR-0029 决定 3 的关系

ADR-0029 决定 3 要求「瘦身只做删除与合并，不引入新能力」。本 ADR 属于安装自包含，
不是瘦身批的能力扩张：不新增 flag，不新增 error kind 或 result 键，只给既有 webhook
通知补一条凭据来源，投递行为、通知投影与失败语义都不变。按 ADR-0029 决定 1 的举证
纪律，保留或新增机制由主张方出示依据：#171 的目标是让运行环境变量极简的调用方不写
包装脚本也能首次派发成功，而「静默 off 是主要风险」意味着这条凭据来源是安装自包含的
必要条件，不是「以后可能有人用」的推测。

## Considered Options

- **只认环境变量（现状）**：极简环境变量下必须改宿主环境或写包装脚本，违背 Q4/Q7，否。
- **只认文件**：破坏既有环境变量部署，且无法按实例临时覆盖，否。
- **键级混搭回退**：URL 与 secret 来源不同会导致难以察觉的错配与排障噪音，否。
- **校验权限 / 自动创建文件**：新增失败面与写操作，违背「失败静默、不新建」的窄边界，否。
- **新增 error kind / result 键**：webhook 只是通知，静默 off 与现状一致；加键会扩张
  result 封闭白名单，否。
- **loop 自建通用配置文件**：ADR-0009 已否（新复杂度税）；本决定只允许一个调用方放置的
  凭据文件并限定只读，不恢复通用配置，否。

## Consequences

- 调用方把 `loop/` 整目录放到位、在 `scripts/` 同级放 `webhook.env`（600），不必改宿主
  环境即可首次派发；进程环境变量仍可优先覆盖。
- 隐私：文件被 `.gitignore` 忽略，仓库只留 `webhook.env.example` 占位；解析不写
  os.environ、不回显内容，secret 不进 stdout/stderr/台账/result。
- 主要风险是**静默 off**：文件放错位置或格式不被识别时不会报错。只能靠部署阶段在目标
  机器真实触发一次 webhook 唤醒来验通；本 ADR 不把该验证折进代码。
- Grok 云端 `SKILL.md` 副本靠部署门纪律同步，不新增漂移检测（Q10）。
