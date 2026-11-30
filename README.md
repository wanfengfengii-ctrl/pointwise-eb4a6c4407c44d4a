# 柳桥社区电台双路延时播出服务

编排员封存审听通过的节目，值班员把同一节目分别装进快、慢路。两路依各自本地时刻播出。值班员可在两路尚未出声时删去一个源段，交班员可按固定节目核对实际播出的内容和出处。

需要 Python 3.11 和标准库。本机 HTTP 服务从项目根目录启动，状态目录可在重开时复用。

```sh
python3 -B -m output.http --data station-data --port 8765
python3 -B check_project.py
python3 -B -m tests.support
```

`check_project.py` 是控制台提供的完整原回归入口。demo 用两个独立路库推进样例，并根据实际实播签报。测试与 demo 使用各自的临时目录和本机临时端口。每组状态目录由一个服务进程打开，快、慢路分别写入自己的 SQLite 文件。值班台目录保存已审素材、封版节目、删音原单及班报。每次启动补齐缺失样例键，维护过的键保留，节目继续引用封版时复制的内容。

## JSON HTTP

路别为 `fast`、`slow`。编号使用非空字符串，路径中的编号须做 URL 编码。起拍、延时和推进目标为非负整数，段长为正整数。初始游标为 `-1`。游标包含已经到达的拍，安装须在该路尚未到达的槽窗内。

| 请求 | 输入 | 结果 |
| --- | --- | --- |
| `POST /programs` | `program_id`、`segments`，每段含 `clip_id` 和 `duration` | 201，固定节目和按提交顺序编号的 `sources` |
| `POST /feeds/{feed}/programs` | `program_id`、`start_tick`、`delay` | 201，有序 `slots` |
| `POST /feeds/{feed}/advance` | `target_tick` | 200，`tick`、`status` 和这次新提交的 `played`；争议槽前为 `pending` |
| `GET /feeds/{feed}/played?program_id=A` | `program_id` 查询参数 | 200，按路内首播顺序的实际记录数组 |
| `POST /cuts` | `request_id`、`program_id`、`source_no` | 200，原单及当前状态 |
| `GET /cuts/{request_id}` | 原请求号 | 200，续办待查单并返回当前状态或原终局 |
| `POST /reviews` | `report_id`、`program_id` | 200，`pending` 及 `missing`，或 `sealed` 及逐源段 `rows` |
| `GET /reviews/{report_id}` | 班报号 | 200，原定稿；无定稿时 404 |

非法输入为 422。未知节目、源段、路别或查询编号为 404。同号异参、节目号重复、同路重复安装、排播交叠、安装到已到达的拍或倒退推进为 409。资源冲突保留已有状态。已知节目当前无实播时，查询返回空数组。

槽窗以 `start_tick`、`end_tick` 表示，包含起拍。先播段数和时长会影响后续段的起拍，同素材重复使用仍各有一个源段号。以 `samples/shift.json` 为例，起拍 100，快路延时 0，慢路延时 3。前 40 段各 1 拍，第 41、42、43 段分别为 2、3、1 拍。第 42 段的快路槽为 [142,145)，慢路槽为 [145,148)。实播记录含路别、节目、源段、槽窗、路内序号、拍长、`kind` 和内容符号。静音 `silence:3` 表示覆盖原来的 3 拍。

删音状态为 `pending`、`success` 或 `too_late`。两路都已排除首播原声且均未实播，才签成功。签成功前入队的动作依实际执行时的资格决定内容。查实一路已经实播原声时，这笔删音来不及，另一条路仍播原节目。重复提交已有请求号及同一目标，仍领原结局。用新号申请已经实播的目标时，该新请求来不及，既有实播及先前签发的结果保留。班报只在两路实播齐全时签存，按固定源段顺序列出来源、每路实播、关联删音终局及内容归类。签发后办理的删音可以出现在之后另号签发的班报中。

## 确定性走拍

以 `--fixtures` 启动时附加本机 `POST /controls`，输入 `feed`、`program_id`、`source_no`、`operation`。`hold_action` 在入队后扣留首播动作；`lose_reply` 让首播先提交，再断开当前 HTTP 响应，并暂扣删音台对该槽的确认回报；`withhold_fact` 只扣留删音确认回报；`release` 恢复该槽；`replay` 重投该路已经入队的动作，返回首次实际记录和是否本次新播。重投未播动作仍须遵守本地槽序。实播历史供值班人员直接查阅，确认回报由路端与删音台交接。夹具控制在同一状态目录重开时保留。普通启动关闭夹具入口。
