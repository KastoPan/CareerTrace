# 材料文件导入设计

> 状态：首版已实现  
> 更新时间：2026-09-16

## 1. 目标与边界

用户可以通过“上传文件”或“粘贴文本”导入简历及职业材料。首版支持：

| 输入 | 支持范围 | Evidence 定位 |
| --- | --- | --- |
| DOCX | 标题、正文段落、列表、表格单元格 | 段落序号；或表格、行、列；附标题路径 |
| PDF | 含可复制文本的普通 PDF | 页码、页内块序号 |
| TXT | UTF-8 纯文本 | 标题路径、字符范围、块序号 |
| Markdown | UTF-8 Markdown | 标题路径、字符范围、块序号 |
| 粘贴文本 | 页面输入的文本或 Markdown | 标题路径、字符范围、块序号 |

首版不支持旧版 `.doc`、OCR、扫描件版面还原、图片内容识别、带密码 PDF、加密或含宏 Word 文件。扫描 PDF 必须明确失败，不能生成正文为空却显示成功的材料。

## 2. 导入链路

```text
文件/文本
  → 入口互斥与大小检查
  → 扩展名、文件签名、容器安全校验
  → 格式解析与文本标准化
  → 带来源坐标的 Evidence 切分
  → 重复片段合并定位
  → Material + 不可变 MaterialVersion + Evidence 原子提交
  → corpus_revision + 1
```

解析发生在数据库写入之前。任一步失败都返回 `422`，由请求事务回滚，不留下只有 Material、没有 Evidence 的半成品。

## 3. 不可变版本与双哈希

每次导入创建新的 `MaterialVersion`，同时保存：

- `source_blob`：上传的原始字节；粘贴文本为 `null`；
- `source_file_hash`：原始字节的 SHA-256，用于验证原文件未变化；
- `normalized_text`：供检索、模型调用和重放使用的标准化文本；
- `content_hash`：标准化文本的 SHA-256，用于内容去重；
- `source_format/source_filename/source_media_type/source_size_bytes`：来源元数据；
- `parser_version`：解析器契约版本，解析逻辑变化时可定位和重建。

原文件哈希与正文哈希不能合并：两个版式不同的文件可能产生相同正文，而同一文件在解析器升级后也可能得到不同正文。

当前单用户 MVP 以数据库 `bytea` 保存不超过 10 MB 的文件，以获得简单的事务一致性。生产化迁移对象存储时，使用私有不可变对象键替换 `source_blob`，保留其余字段和下载权限检查。

## 4. Evidence 定位规则

定位信息写入 `Evidence.locator_json`，并始终包含 `source_format`、`parser_version` 和全局 `block_index`。

PDF 示例：

```json
{
  "source_format": "pdf",
  "parser_version": "pdf-text-v1",
  "page_number": 2,
  "page_block_index": 3,
  "block_index": 8
}
```

DOCX 表格示例：

```json
{
  "source_format": "docx",
  "parser_version": "docx-v1",
  "table_index": 1,
  "row_index": 2,
  "column_index": 3,
  "heading_path": ["项目经历"]
}
```

同一版本内相同文本受数据库唯一约束。解析器保留第一处作为主定位，并把其余位置写入 `duplicate_locators`，避免重复页眉或合并单元格导致导入失败。

## 5. 安全与资源限制

默认限制可通过 `CAREERTRACE_MATERIAL_*` 环境变量配置：

- 原文件最大 10 MB；
- PDF 最多 50 页；
- 解析后文本最多 100 万字符；
- DOCX 最多 2000 个 ZIP 条目，解压后总大小最多 50 MB；
- 文件名只保留 basename，不能形成服务器路径；
- PDF 校验 `%PDF-` 签名；DOCX 校验 ZIP 签名和 `word/document.xml`；
- DOCX 拒绝加密条目与 VBA 宏；
- TXT/Markdown 拒绝 NUL 字节与非 UTF-8 内容。

客户端的 `accept` 只改善选择体验，不属于安全边界。服务端不信任浏览器提交的 MIME，也不会执行文档中的宏或外部资源。

## 6. HTTP 契约与错误语义

`POST /api/v1/materials` 使用 `multipart/form-data`：

- 必填：`display_name`、`kind`；
- 二选一：`file` 或 `content`；
- 两者都传或都不传：`422`；
- 不支持、损坏、加密、过大、无可提取文本：`422`，返回可读原因；
- 成功：`201`，返回 Material、MaterialVersion 和 Evidence。

`GET /api/v1/material-versions/{version_id}/source` 下载原文件，响应带 `Cache-Control: private, no-store` 和 `X-Content-Type-Options: nosniff`。粘贴文本没有原文件，因此返回 `404`。

## 7. 前端行为

导入弹窗默认选择“上传文件”，也可切换到“粘贴文本”。界面在提交前展示格式、大小和 OCR 限制。导入成功后刷新材料、Evidence 和职业事实查询；Evidence 卡片显示 PDF 页码或 Word 段落/表格坐标。

## 8. 后续演进

建议按实际样本和评测结果推进，而不是直接把更多格式塞进同一同步请求：

1. OCR 作为独立、可重试的异步解析 Job，并在 UI 标记 OCR 来源与置信度；
2. 大文件改存私有对象存储，下载继续经过 Profile 作用域检查；
3. 解析耗时超过同步预算后迁移到队列，MaterialVersion 进入 `processing/ready/failed` 状态；
4. 增加页级渲染坐标，使 PDF Evidence 能高亮原页面区域；
5. 用真实简历样本建立解析回归集，覆盖双栏 PDF、表格简历、重复页眉和中英文混排。
