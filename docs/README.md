# 开发参考材料索引

本目录用于说明代码实现所依据的硬件、系统、驱动和接口材料。代码包只提交可复核的工程源码、测试、部署脚本和脱敏示例，不复制体积较大或带授权限制的原始资料包。

## 参考材料类别

| 类别 | 用途 | 开发工作区来源 |
|---|---|---|
| 龙芯 2K0300 开发板资料 | 板卡启动、网络、摄像头、Buildroot、交叉编译和系统固化依据 | `02_bsp/docs-2k0300/` |
| BSP 与 Buildroot 材料 | 对照 BSP1/BSP2、rootfs、工具链、CUPS 构建可行性 | `02_bsp/build-2k0300/`、`02_bsp/buildroot-2024.08_bsp2_reference/` |
| DP26 打印材料 | DP26 驱动、CUPS 配置、lpapi、打印链路兼容性分析 | `01_dp26_materials/original_project_files/` |
| 板端本地服务研究记录 | 摄像头采集、本地 HTTP 服务、二维码生成、打印协议和运行基线 | `05_research_notes/` |
| 材料清点与取舍记录 | 原始材料复制来源、保留/排除依据和目录边界 | `00_context/COPY_INVENTORY.md`、`00_context/KEEP_DISCARD_MANIFEST.md`、`PROJECT_STRUCTURE.md` |

## 不随代码包复制的内容

- 原始 PDF、SDK、驱动包、Buildroot 源码树和历史实验输出体积较大，不适合放入重要代码包。
- 第三方驱动、工具链和平台文档可能带有独立授权或分发边界，提交包只记录索引。
- 项目过程记录、长篇操作手册和材料撰写稿属于报告/视频准备材料，不作为代码包内容。

## 代码包内可复核内容

- `service/`：追溯服务、数据模型、管理接口、云端 DeepSeek 建议服务和测试。
- `board/`：板端 HTTP 服务、Qt 采集客户端、冷启动固化脚本和板端测试。
- `provisioning/`：设备注册、令牌、端口分配、吊销和 Nginx 配置生成。
- `deploy/`：VPS、板端服务、SSH 隧道和 systemd 部署模板。
- `docs/CONFIGURATION_REFERENCE.md`：提交包内主要环境变量和占位符说明。
