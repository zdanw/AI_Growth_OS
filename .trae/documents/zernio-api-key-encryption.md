# Zernio API Key 静态加密（Encryption at Rest）

## Context

- **问题**：`ZernioApiKey.api_key`（[models/zernio_key.py#L23](c:/SEO/backend/app/models/zernio_key.py)）以明文 Text 存于 PostgreSQL。DB 备份、导出文件或数据库访问凭据泄露 = 第三方 API 凭证直接泄露。`mask_api_key()` 仅是展示层脱敏。
- **目标**：落库静态加密，同时保留既有语义：(1) `(site_id, api_key)` 唯一去重 → 409「Key 已存在」；(2) 存量明文平滑迁移；(3) 消费链路（Reddit 同步/发布）零感知。
- **关键约束**：Fernet（AES-128-CBC + HMAC，随机 IV）同一明文每次密文不同 → 原 `UniqueConstraint("site_id", "api_key")` 加密后失效 → 必须引入**确定性哈希列**承接唯一约束。

## 现状代码路径（已核实）

| 用途 | 位置 |
|---|---|
| 写入点（唯一） | [api/v1/reddit.py#L681-L732](c:/SEO/backend/app/api/v1/reddit.py) `create/update_zernio_key`（依赖 IntegrityError 转 409） |
| 消费点 | [services/reddit_client.py#L184-L210](c:/SEO/backend/app/services/reddit_client.py) 读 `row.api_key` → [services/zernio_keys.py#L41-L50](c:/SEO/backend/app/services/zernio_keys.py) `client_for_key` → zernio_client Bearer 头 |
| 展示点 | [api/v1/reddit.py#L583-L591](c:/SEO/backend/app/api/v1/reddit.py) `_key_out` → `mask_api_key(row.api_key)` |
| 查询过滤 | **无任何按 `api_key` 的 WHERE 过滤**（仅构造 + 读属性）→ TypeDecorator 全透明方案安全 |
| 迁移链 head | `r019_content_feedback`（down_revision 链已确认） |
| 现有测试 | [tests/test_zernio_keys.py](c:/SEO/backend/tests/test_zernio_keys.py)（ORM 造数，无裸 SQL 断言 api_key） |

## 方案

### 1. 新建 `app/core/crypto.py`（静态加密工具，通用可复用）
- `_derive_fernet()`：`settings.ENCRYPTION_KEY or settings.SECRET_KEY` → sha256 → urlsafe_b64 → `Fernet`（模块级缓存单例）
- `encrypt_value(plain) -> str`：`PREFIX = "enc:v1:"` + Fernet token
- `decrypt_value(value) -> str`：无 `enc:v1:` 前缀 → **原样返回（存量明文兼容）**；解密失败（`InvalidToken`，如 SECRET_KEY 轮换）→ `raise AppException("API Key 解密失败：加密密钥不匹配")`（`app/core/errors.py`）
- `compute_key_hash(plain) -> str`：HMAC-SHA256（同一派生材料作 pepper）hexdigest —— 确定性，用于唯一约束
- `class EncryptedText(TypeDecorator)`：`impl = Text`，`cache_ok = True`；bind 时 `encrypt_value`，result 时 `decrypt_value`——**所有 ORM 读写自动加解密，端点与服务层零改动**

### 2. 模型 `app/models/zernio_key.py`
- `api_key` 列：`Text` → `EncryptedText()`（DB 列类型不变，无需 ALTER 列类型）
- 新增 `api_key_hash: Mapped[str] = mapped_column(String(64), nullable=False)`
- `UniqueConstraint("site_id", "api_key")` → `UniqueConstraint("site_id", "api_key_hash", name="uq_zernio_api_keys_site_hash")`
- `@validates("api_key")`：赋值时自动同步 `api_key_hash`（构造与 `row.api_key = ...` 更新均覆盖）

### 3. 配置 `app/core/config.py`
- 新增 `ENCRYPTION_KEY: str = ""`（注释：不设则从 SECRET_KEY 派生；**轮换 SECRET_KEY 前必须先固化独立 ENCRYPTION_KEY**，否则存量密文不可解）
- `validate_production()` 增加一条：若设置了 ENCRYPTION_KEY 但过弱（<32 字符或命中 `_WEAK_SECRET_MARKERS`）→ 报错；未设置不阻断（fallback 生效，本地/魔搭零破坏）

### 4. 迁移 `alembic/versions/r020_zernio_key_encryption.py`（`down_revision = "r019_content_feedback"`）
- `upgrade()`：
  1. `op.add_column` 加 nullable `api_key_hash`
  2. 逐行数据迁移（`op.get_bind()` 裸 SQL）：`plain = decrypt_value(api_key)`（明文 passthrough）→ `UPDATE ... SET api_key = encrypt_value(plain), api_key_hash = compute_key_hash(plain)`（幂等：已有 `enc:v1:` 前缀的行重跑安全）
  3. `alter_column api_key_hash nullable=False` → `drop_constraint uq_zernio_api_keys_site_api_key` → `create_unique_constraint (site_id, api_key_hash)`
- `downgrade()`：逐行 `api_key = decrypt_value(api_key)` 还原明文 → 删 hash 列 → 恢复旧唯一约束
- 旧约束保证存量无重复 (site_id, 明文 key) → hash 回填不会撞唯一约束，迁移必然成功

### 5. `requirements.txt`
- 显式声明 `cryptography>=41`（已由 `python-jose[cryptography]` 传递安装，仅补直接依赖声明）

### 6. 测试 `tests/test_zernio_key_crypto.py`（新建）
- `encrypt/decrypt` roundtrip；无前缀明文 passthrough；同明文两次加密密文不同；hash 确定性且不同明文不同 hash
- ORM 写入 → 裸 SQL 断言库内值带 `enc:v1:` 前缀且 `api_key_hash` 非空；ORM 读回明文
- 同 site 重复 key → IntegrityError（409 语义）；PATCH 更新 key → hash 跟随变化
- 回归现有 `tests/test_zernio_keys.py`

## 不改动
- API 端点（reddit.py）：TypeDecorator + @validates 使创建/更新/409/脱敏逻辑原样保留
- 消费链路（reddit_client.py / zernio_keys.py / zernio_client.py）：读 `row.api_key` 自动解密
- `mask_api_key()` 本身

## 验证
1. `conda run -n SEO python -m pytest tests/test_zernio_key_crypto.py tests/test_zernio_keys.py -q`
2. `conda run -n SEO alembic upgrade head`（本地 docker PG seo-postgres）→ 裸查 `zernio_api_keys` 确认存量行已变 `enc:v1:` 且 hash 回填；重复执行幂等
3. `alembic downgrade -1` → `upgrade head` 往返验证
4. 手动链路：API 建 key → 裸查表为密文 → GET /zernio-keys 仍显脱敏 → `POST /reddit/zernio-keys/sync`（Reddit 账号同步）仍正常消费

## 风险与说明
- SECRET_KEY 轮换会使存量密文不可解（JWT 会话同时也会失效）——config 注释 + 生产校验提示引导设置独立 `ENCRYPTION_KEY`
- 魔搭部署：无新增必填环境变量；数据迁移随 `alembic upgrade head` 执行
- 加解密仅增加毫秒级 CPU 开销，key 数量极小，无性能影响
