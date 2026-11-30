# spoon-analyzer

Java 源码深度语义分析器，基于 [Spoon](https://github.com/INRIA/spoon) 实现，为 AI Code Reader 提供 Java 项目的精确调用图、Spring DI 注入关系、MyBatis 映射与分支条件分析。

后端通过 `app/core/parser/java_dual_engine_parser.py` 调用本工程产出的 jar，与 tree-sitter 引擎形成双引擎互补：tree-sitter 负责快速全量扫描，Spoon 负责需要类型信息的精确分析。

## 构建

本仓库**不分发构建产物**，需自行构建：

```bash
cd spoon-analyzer
mvn package
```

产物位于 `target/spoon-analyzer.jar`。

后端按以下顺序探测 Java 运行环境：`JAVA_HOME` → `PATH` → 系统 JDK 目录（含 macOS `/Library/Java/JavaVirtualMachines/*`）。**未安装 JDK 时 Spoon 引擎会自动跳过，仅降级为 tree-sitter 解析，不影响其他功能。**

## 独立运行

```bash
java -jar target/spoon-analyzer.jar <项目根目录> [输出JSON路径]
```

## 依赖与许可证

- Spoon 11.2.0 — **CeCILL-C**（弱 copyleft）
- jackson-databind 2.17.2 — Apache-2.0

对外分发构建出的 fat jar 时需遵守上述许可证义务（详见仓库根目录 [THIRD_PARTY.md](../THIRD_PARTY.md)）。
