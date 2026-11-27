---
title: 并发报销为什么会把预算扣成负数？——FastAPI 事务与数据库锁
type: tutorial
date: 2026-11-07
series: ai-app-engineering
chapter: 0.2
order: 2
summary: 通过条件 UPDATE 乐观锁、独立请求级 AsyncSession 与异常回滚防止并发超扣预算。
draft: false
---

报销单通过发票字段校验之后，下一步通常是把申请金额写进数据库，同时从部门可用预算里把对应额度扣掉。

如果服务只有你一个人在本地点几下，先查一下余额够不够，再减掉申请金额，通常看不出什么异常。

但只要接口放进异步 Web 服务里并发处理，就会出现一个让人意外的账务故障：部门预算明明只剩 `1000.00` 元，两个人几乎同时各自提交 `800.00` 元报销，结果两笔申请都提示审批成功，数据库里的剩余预算变成了 `-600.00`。

问题出在“在应用层代码里判断余额”和“真正更新数据库行”之间存在时间窗口，两笔请求都看到了同一个旧余额。

---

## 先用模型与 Alembic 把账本结构定下来

做业务接口前，先把数据库表结构和接口出入参固定住。报销预算和申请记录放在两张关联表里，`DepartmentBudget` 额外带了一个 `version` 字段，后面用来处理并发冲突。

核心模型定义在 `models.py`：

```python
# models.py（节选）
from decimal import Decimal
from sqlalchemy import ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """SQLAlchemy 2.x 声明式基类。"""


class DepartmentBudget(Base):
    """部门年度/月度报销预算表。"""

    __tablename__ = "department_budgets"

    department_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    total_limit: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    remaining_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    # 乐观锁版本号：每次成功扣减预算自动加 1
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ExpenseClaim(Base):
    """已落库的报销申请记录表。"""

    __tablename__ = "expense_claims"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    department_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("department_budgets.department_id"), nullable=False
    )
    employee_id: Mapped[str] = mapped_column(String(64), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="APPROVED")
```

这里有两点和账务稳定性直接相关：

一是金额列统一用数据库的 `Numeric(12, 2)` 对应 Python 的 `Decimal`，不在数据库里存 `Float`，避免分厘金额出现舍入误差。

二是表结构通过 Alembic 迁移脚本 `migrations/versions/001_create_budget_and_claims.py` 显式创建，不在接口启动时临时建表。`claim_id` 上的唯一约束会在重复提交同一单号时兜底抛出 `IntegrityError`，接口层可以据此返回 `409 Conflict`。后续排查表结构与线上版本不一致时，直接执行 `alembic current` 或对照迁移文件版本号即可定位。

在 FastAPI 里，每个请求通过 `database.py` 里的 `make_session_dependency` 获取独立的 `AsyncSession`：

```python
# database.py（节选）
def make_session_dependency(
    session_factory: async_sessionmaker[AsyncSession],
) -> Callable[[], AsyncIterator[AsyncSession]]:
    """生成给 FastAPI Depends 使用的请求级 Session 依赖。"""

    async def _get_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    return _get_session
```

不要把同一个 `AsyncSession` 实例做成全局变量给所有请求共用。`AsyncSession` 本身不是并发安全的对象，放到请求级依赖里，每个并发请求各用各的连接与事务边界，接口返回时自动归还连接。

---

## 并发扣减为什么会把预算变成 `-600.00`

直观的写法是：先查一次余额，判断 `current_remaining < payload.amount` 就报错；判断通过后，再去数据库执行扣减并插入报销记录。`expense_api.py` 里的 `/claims/unsafe` 接口演示的就是这种写法：

```python
# expense_api.py（/claims/unsafe 核心片段）
async with session.begin():
    row = await session.execute(
        select(
            DepartmentBudget.remaining_amount,
            DepartmentBudget.version,
        ).where(DepartmentBudget.department_id == payload.department_id)
    )
    snapshot = row.one_or_none()
    if snapshot is None:
        raise HTTPException(status_code=404, detail=f"部门 {payload.department_id} 不存在")

    current_remaining, _ = snapshot
    if current_remaining < payload.amount:
        raise HTTPException(status_code=400, detail="部门预算不足")

    # 模拟“校验通过之后、真正写入数据库之前”的异步 I/O 窗口
    await _wait_race_hook(request, "unsafe_after_check")

    # 直接在数据库做相对扣减且不带 remaining_amount >= amount 条件：
    # 两个并发请求都通过了上面的 if 判断，最终余额会被扣成负数
    await session.execute(
        update(DepartmentBudget)
        .where(DepartmentBudget.department_id == payload.department_id)
        .values(
            remaining_amount=DepartmentBudget.remaining_amount - payload.amount
        )
    )
```

把两个 `800.00` 元的请求同时发给 `/claims/unsafe`（初始预算 `1000.00`），测试里用 `asyncio.Barrier(2)` 让两个协程同时停在 `_wait_race_hook`，实际发生的时间线是这样的：

1. 请求 A 读到 `remaining_amount = 1000.00`，`1000 >= 800`，通过检查。
2. 在请求 A 挂起等待 I/O 时，事件循环切换给请求 B；请求 B 也读到 `1000.00`，同样通过检查。
3. 两个请求先后执行 `UPDATE ... SET remaining_amount = remaining_amount - 800`。
4. 第一笔提交把余额改为 `200.00`，第二笔提交在 `200.00` 的基础上再减去 `800.00`，数据库里的最终余额变成 `-600.00`，且两笔报销单都显示 `APPROVED`。

注意这里即使加了 `async with session.begin():` 也没用。在 SQLite 的默认 `DEFERRED` 事务以及 PostgreSQL 的 `READ COMMITTED` 隔离级别下，普通的 `SELECT` 不会锁住这行数据不让别的事务读；两个事务各自开启、各自读到 `1000.00`，检查逻辑在内存里就已经放行了。

---

## 用乐观锁与事务边界守住并发和异常

要消除“检查”和“扣减”之间的时间差，做法是把判断条件直接写进同一条数据库 `UPDATE` 语句的 `WHERE` 子句里，同时用 `version` 字段实现乐观锁（Optimistic Locking）。

`expense_api.py` 中的正式接口 `POST /claims` 采用如下逻辑：

```python
# expense_api.py（/claims 核心片段）
for attempt in range(MAX_OPTIMISTIC_RETRIES):
    try:
        async with session.begin():
            row = await session.execute(
                select(
                    DepartmentBudget.remaining_amount,
                    DepartmentBudget.version,
                ).where(DepartmentBudget.department_id == payload.department_id)
            )
            snapshot = row.one_or_none()
            if snapshot is None:
                raise HTTPException(status_code=404, detail=f"部门 {payload.department_id} 不存在")

            current_remaining, current_version = snapshot
            if current_remaining < payload.amount:
                raise HTTPException(status_code=400, detail="部门预算不足")

            if attempt == 0:
                await _wait_race_hook(request, "safe_after_read")

            # 把“版本一致”和“余额充足”放进同一条 SQL 的 WHERE 子句里原子执行
            update_result = await session.execute(
                update(DepartmentBudget)
                .where(
                    DepartmentBudget.department_id == payload.department_id,
                    DepartmentBudget.version == current_version,
                    DepartmentBudget.remaining_amount >= payload.amount,
                )
                .values(
                    remaining_amount=DepartmentBudget.remaining_amount - payload.amount,
                    version=DepartmentBudget.version + 1,
                )
            )

            if update_result.rowcount != 1:
                # 走到这里说明并发事务抢先修改了该部门预算；先读最新余额区分原因
                latest_remaining = await session.scalar(
                    select(DepartmentBudget.remaining_amount).where(
                        DepartmentBudget.department_id == payload.department_id
                    )
                )
                if latest_remaining is not None and latest_remaining < payload.amount:
                    raise HTTPException(status_code=400, detail="部门预算不足")
                raise _OptimisticConflictError()

            claim = ExpenseClaim(
                claim_id=payload.claim_id,
                department_id=payload.department_id,
                employee_id=payload.employee_id,
                amount=payload.amount,
                status="APPROVED",
            )
            session.add(claim)
            # flush 把 INSERT 发往数据库提前暴露唯一键等约束冲突，但尚未提交
            await session.flush()

            # 若后续步骤失败，离开 async with session.begin() 时会整笔回滚预算扣减与单据
            _maybe_fail_audit(payload)
            ...
```

这段实现里有三个直接服务于下游和排障的设计：

第一，为什么不直接做 `session.get()` 读出 ORM 对象，然后在 Python 里改 `budget.remaining_amount -= payload.amount`？因为那样在同一个 `Session` 里混合执行核心 `UPDATE` 时，SQLAlchemy 的身份映射（Identity Map）缓存里还留着旧值，容易读到陈旧数据；显式用 `select(col1, col2)` 只查标量字段并用条件 `UPDATE` 改库，既绕开内存缓存偏差，又能靠 `update_result.rowcount` 精确知道抢锁是否成功。

第二，下游和客户端可以根据返回的状态码明确区分三种失败：`400` 表示额度真的不够，不需要重试；`409` 表示同一报销单号重复提交（唯一索引拦截）或极端高并发下超过重试上限；`500` 表示下游依赖异常，且在 `async with session.begin():` 退出时已经整笔回滚，预算和报销单都没有部分落库。

第三，线上排查并发异常时，优先查两个数字：一是 `department_budgets.version` 的递增次数是否与 `expense_claims` 里的成功记录条数对齐；二是日志中 `409` 的出现频率，如果某个大部门频繁触发 `409` 或重试耗尽，说明乐观锁碰撞偏高。

---

## 运行并发与回滚测试

如果尚未安装本课所需依赖，在仓库根目录虚拟环境中安装（无需外部模型与数据库服务）：

```powershell
.venv/Scripts/python.exe -m pip install fastapi==0.139.2 sqlalchemy==2.0.51 aiosqlite==0.22.1 alembic==1.20.1 pydantic==2.13.4 httpx==0.28.1 pytest==9.0.3
```

运行第 0.2 篇的全部离线验收测试：

```powershell
.venv/Scripts/python.exe -m pytest course/lesson_02/test_0_2.py -v
```

测试文件 `test_0_2.py` 验证了 5 种确定性场景：

1. **Alembic 迁移与回退**：对临时数据库执行 `upgrade head`、`downgrade base` 再 `upgrade head`，确认表和约束按版本创建和清理。
2. **并发超扣复现**：`POST /claims/unsafe` 在 `asyncio.Barrier(2)` 并发窗口下，两笔 `800.00` 请求全部返回 `201`，预算被扣成 `-600.00`。
3. **并发超扣拦截**：`POST /claims` 在同样的并发窗口下，一笔返回 `201`、一笔返回 `400`，最终余额停在 `200.00`，`version` 变为 `2`。
4. **乐观锁自动重试**：初始预算 `1000.00`，两笔并发 `300.00` 请求同时读到 `version=1`；一笔先赢，另一笔检测到 `rowcount == 0` 且余额仍充足，自动重读 `version=2` 后提交成功，最终余额 `400.00`、`version=3`。
5. **异常整体回滚与重复单据拦截**：开启 `simulate_audit_error=True` 后接口返回 `500`，余额保持 `1000.00` 不变、无孤立报销单；重复提交相同 `claim_id` 返回 `409` 且不二次扣款。

---

## 边界：乐观锁、PostgreSQL 行锁与适用范围

本篇实验在本机通过 `aiosqlite` 运行，尚未在真实 PostgreSQL 实例上实测；需要注意不同数据库和冲突强度下的边界：

- **SQLite 与 PostgreSQL 行锁差异**：SQLite 不支持行级排他锁（`SELECT ... FOR UPDATE`），它依赖文件级写锁。如果生产数据库换成 PostgreSQL，除了继续使用本篇的乐观锁写法，也可以在 `session.begin()` 内改用 `select(DepartmentBudget).where(...).with_for_update()` 获取行锁（悲观锁），让第二个事务在数据库层排队等待第一个事务提交。
- **乐观锁不适合超高频热点行**：本篇把重试上限设为 `MAX_OPTIMISTIC_RETRIES = 3`。如果月末所有员工都在同一秒抢同一个总部门的预算，乐观锁会导致大量事务反复重读和失败，此时应改用 PostgreSQL 的行级悲观锁（`with_for_update`）或把扣减请求放进任务队列串行消化。
- **数据库层防御**：本篇 `001_initial` 迁移为了对照演示 `/claims/unsafe` 扣出 `-600.00` 的现象，没有在表定义里加 `CHECK (remaining_amount >= 0)`；进入正式项目时，建议补上该约束作为最后一道数据防线。

下一篇 `0.3` 会把这套服务和真实测试隔离、Docker Compose 中的 PostgreSQL 拉起来，检查不靠单文件数据库时怎么保证接口在 CI 里稳定运行。
