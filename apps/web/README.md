# CareerTrace Web

CareerTrace 的 Web 客户端，提供材料管理、职业事实审核、目标岗位分析、建议反馈与 Career Copilot 对话界面。

## 技术栈

- React + TypeScript
- Vite
- Ant Design
- TanStack Query

## 本地运行

先按照仓库根目录 [README](../../README.md) 启动数据库与 API，然后运行：

```bash
npm install
npm run dev
```

默认访问地址为 `http://127.0.0.1:5173`。前端默认连接 `http://127.0.0.1:8000/api/v1`，如需修改可设置 `VITE_API_BASE_URL`。

## 检查

```bash
npm run lint
npm run build
```
