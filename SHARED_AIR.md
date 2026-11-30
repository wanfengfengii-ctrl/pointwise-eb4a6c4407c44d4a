# 展厅共用外放

## 值班办理

继续用 `POST /programs` 冻结节目。办理试用的节目恰有一个源段，首次安装时尚无普通安装和已受理删音。两路继续用 `POST /feeds/{feed}/programs` 安装，除了原字段，再各传 `"shared_air": {"latest_tick": 13}`。原槽起拍 `start_tick + delay` 是最早起播拍。最早和最晚起播拍均包含，最晚不得早于最早，最晚起播也须容纳节目拍长。第一次安装确定节目是否试用，同一节目两路使用同一模式，冲突返 409。普通路内顺序照常。所有试用安装使用同一台扬声器。

用原推进入口走到试用槽排入待播。槽未结清时仍遵守原路内次序。普通推进和夹具的 `replay` 在待办槽不能产生新实播，原普通删音请求遇试用节目返回 409。

`POST /shared-air` 传 `program_id`、`feed` 和 `operation_id`，按已排入的试用槽办理，设备时钟给出首次请求起拍。办理号在整个服务内唯一。窗内首次请求即固定节目、路别和请求拍，同号续办仍核原拍；其它拍用新号。尚未排入待播、已知冲突、窗外新办、已办号改参返回 409。相关结果或首次资格待核返回 202，正文状态为 `pending`。已播返回 200 及本次设备原执，同号重开可复领。标识、未知对象和非法输入的约定沿用 README。

`GET /shared-air?program_id=P&feed=fast` 返回 200 和当前路状态 `waiting`、`pending`、`played` 或 `missed`。查询可核回已发生的结果，不触发出声。未收到回执时仍可能已经出声。能确认从未播且旧令不再可能起声后，过窗才记 `missed`。结果都带 `program_id`、`feed`、`source_no` 和 `status`。实播另带 `operation_id`、`device_receipt_id`、实际 `start_tick`、`end_tick`、`duration` 和 `content`。原 `/played` 在试用节目仍只列实播，试用实播携带上述设备执号和实际起止。已核实播前不能用原计划槽替代设备原执。

班报仍用 `POST /reviews` 按原报告号办理，`GET /reviews/{report_id}` 领定稿。欠核沿用 `pending` 和原 `missing` 中的路别、源段。试用班报仍在 `rows` 列原段及两路 `actual`。每路列实播结果或确定的 `missed`；错窗没有设备实播执号、实际出声区间或静音实播。原普通节目和旧班报沿用 README。

## 模拟设备

```sh
python3 -B -m shared_air_device --fixtures --data speaker-demo --port 8765
python3 -B check_shared_air_device.py
```

`POST /speaker-sim` 的 `{ "action": "tick", "tick": 10 }` 推进设备时钟，不推进任一路。时钟重开沿用原值。普通启动支持显式走拍及查询当前拍。夹具模式下，`GET /speaker-sim` 同时给出演练观察者所见的 `played` 实播流水。该流水用于核验实际出声，值班业务的回执读回受下述故障控制。

`POST /speaker-sim` 的 `action=fault` 传 `operation_id` 和布尔项 `hold`、`lose`、`hide`。每次设置替换该号的三项标记，省略项为 false。`hold` 暂扣指令在到机之前，`lose` 让首次实播提交后丢回包，`hide` 让该号回读与可返回的提交结果暂不可见。用 `action=deliver` 和 `operation_id` 模拟扣留原令后来到机。设备只在指令原定拍起声，设备时间走过原定拍后不能补播。清空故障用只含 `action=fault` 和原操作号的请求。

工程提供 `shared_air_device.Speaker`、`SpeakerCommand`、`submit` 和 `lookup`。`submit` 只按单条命令身份及设备拍提交，首次实播后可能抛 `DeviceReplyLost`。`lookup` 可给出 `absent`（当前没有已确认的设备终局）、`unknown`、`expired` 或 `played`。暂扣原令可以与 `absent` 同时出现。扬声器演练设备的原始提交没有节目的班报规则，也没有不同指令之间的区间保障。

## 走拍样例

冻结 P，`intro` 三拍。快路以 10 安装，最晚 10。慢路以 11 安装，最晚 13。两路各自走到槽前等待。设备到 10 后对快路号 F 置 `lose` 和 `hide`，再办 F。设备流水已有 [10,13)，值班结果仍待核。设备到 11 后请求慢路不得起声。设备到 13 用新号再次办理慢路，应实际占 [13,16)。快路出声未核回时班报仍待结；取消 F 的故障后以原号核回，班报按实际区间封存。

另起一次演练。设备在 10 扣留快路原令，第 11 拍才交付，旧令不能出声。能确认未播后，快路结错窗。慢路照常外放。班报按原号签出一笔错窗和一笔设备实播。

`.pointwise-runtime.json` 的 `start` 启动值班接口，`readiness_path` 检查就绪。`setup` 列准备命令。`verify` 核对原业务，`demo` 展示普通班已签的实际记录。均用原有 argv 约定。
