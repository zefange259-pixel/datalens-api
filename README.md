# DataLens API

基于 **Python + FastAPI** 的轻量级数据分析 API 服务，支持上传 **CSV / TSV / XLSX** 文件，自动完成类型推断、数据清洗、统计汇总、相关性分析、异常检测以及多格式报告导出。

> A lightweight FastAPI service for uploading CSV/TSV/XLSX datasets, automatic data cleaning, statistical profiling, anomaly detection, and multi-format report export (CSV / JSON / Markdown / HTML).

## 核心功能

- **多格式文件解析**：支持 `.csv`、`.tsv` 与 `.xlsx`（使用 `zipfile` + `defusedxml` 安全解析，无重型依赖）。
- **自动类型推断**：自动识别 `numeric`、`boolean`、`datetime`、`categorical`、`empty` 列类型。
- **可配置数据清洗**：
  - 去除单元格首尾空白
  - 删除完全空行与重复行
  - 删除指定列
  - 缺失值处理：`keep` / `drop_rows` / `fill_mean` / `fill_median` / `fill_mode` / `fill_zero` / `fill_value`
  - 支持覆盖原数据集或另存为新数据集，并记录清洗历史
- **统计汇总与相关性分析**：
  - 数值列：均值、中位数、标准差、最小值、Q1/Q3/IQR、P95、最大值、总和、零值/负值计数、偏度
  - 分类列：唯一值数、平均长度、Top-K 频次分布
  - 数值列之间的 Pearson 相关系数矩阵
- **异常值检测**：支持 `iqr`（四分位距）、`zscore`（标准分数）、`modified_zscore`（MAD 修正 Z 分数）三种方法及自定义阈值。
- **多格式导出**：一键导出清洗后的 `csv`，或包含统计汇总与异常检测结果的 `json`、`markdown`、`html` 报告。
- **可视化前端界面（DataLens Studio）**：内置零构建 Web 控制台（拖拽上传、示例数据加载、数据清洗配置、数值箱线图、分类柱状图、Pearson 相关性热力图、异常点分布散点图与一键报告导出），无外部 CDN 依赖。
- **开箱即用**：内置 `samples/sales_sample.csv` 示例数据集，含 Dockerfile 与完整测试套件。

## 快速开始

### 1. 安装依赖

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. 启动服务

```bash
uvicorn app.main:app --reload
```

启动后打开浏览器访问：
- **可视化工作台 (DataLens Studio)**: `http://127.0.0.1:8000/`
- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`

### 3. Docker 启动

```bash
docker build -t datalens-api .
docker run -p 8000:8000 datalens-api
```

## API 接口一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/v1/health` | 健康检查 |
| `POST` | `/api/v1/datasets/upload` | 上传 `.csv` / `.tsv` / `.xlsx` 文件（Excel 可传 `?sheet=名称`） |
| `POST` | `/api/v1/datasets/load-sample` | 一键加载内置销售示例数据 |
| `GET` | `/api/v1/datasets` | 列出所有数据集 |
| `GET` | `/api/v1/datasets/{id}?offset=0&limit=10&search=&sort_by=&sort_dir=asc` | 获取元数据与分页/全量检索/排序预览 |
| `DELETE` | `/api/v1/datasets/{id}` | 删除数据集 |
| `POST` | `/api/v1/datasets/{id}/clean` | 执行数据清洗（含按列策略与异常值 `clip`/`drop`）并返回清洗报告 |
| `GET` | `/api/v1/datasets/{id}/summary` | 获取统计汇总与相关性矩阵 |
| `POST` | `/api/v1/datasets/{id}/groupby` | 分组聚合分析（支持 `sum`/`mean`/`median`/`min`/`max`/`count`） |
| `POST` | `/api/v1/datasets/{id}/timeseries` | 时间序列趋势聚合（按 `day`/`week`/`month`） |
| `POST` | `/api/v1/datasets/{id}/anomalies` | 执行异常值检测 |
| `GET` | `/api/v1/datasets/{id}/export?format=html` | 导出 `csv` / `json` / `markdown` / 内嵌 SVG 图表的 `html` 报告 |

### 可选安全配置（环境变量）

- `DATALENS_API_KEY`：设置后，所有 `/api/v1/datasets*` 接口需携带 `X-API-Key` 请求头校验（默认不启用，方便本地直接使用）。
- `DATALENS_CORS_ORIGINS`：逗号分隔的 CORS 白名单（默认 `*`）。

## 使用示例

```bash
# 1. 加载内置示例数据集
curl -X POST http://127.0.0.1:8000/api/v1/datasets/load-sample

# 2. 清洗数据并另存为新数据集
curl -X POST http://127.0.0.1:8000/api/v1/datasets/<dataset_id>/clean \
  -H "Content-Type: application/json" \
  -d '{"drop_duplicates": true, "trim_whitespace": true, "drop_empty_rows": true, "missing_strategy": "fill_median", "save_as_new": true}'

# 3. 获取统计汇总
curl http://127.0.0.1:8000/api/v1/datasets/<cleaned_id>/summary

# 4. 异常值检测（IQR）
curl -X POST http://127.0.0.1:8000/api/v1/datasets/<cleaned_id>/anomalies \
  -H "Content-Type: application/json" \
  -d '{"method": "iqr", "columns": ["revenue"]}'

# 5. 导出 HTML 分析报告
curl -o report.html "http://127.0.0.1:8000/api/v1/datasets/<cleaned_id>/export?format=html"
```

## 运行测试

```bash
python -m unittest discover -s tests -v
```

## 目录结构

```text
datalens-api/
├── app/
│   ├── main.py         # FastAPI 路由与应用入口
│   ├── config.py       # 运行时配置
│   ├── models.py       # Pydantic 请求/响应模型
│   ├── storage.py      # 线程安全本地文件存储
│   ├── parser.py       # CSV/TSV/XLSX 解析与类型推断
│   ├── cleaner.py      # 自动清洗引擎
│   ├── analyzer.py     # 统计汇总与相关性分析
│   ├── anomaly.py      # IQR / Z-score / Modified Z-score 异常检测
│   └── exporter.py     # CSV/JSON/Markdown/HTML 导出
├── samples/
│   └── sales_sample.csv
├── tests/
│   └── test_api.py
├── Dockerfile
├── requirements.txt
├── LICENSE
└── README.md
```

## License

MIT
