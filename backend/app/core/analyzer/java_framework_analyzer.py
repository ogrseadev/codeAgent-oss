"""
Java 框架深度分析器

职责:
1. Spring 依赖注入 (DI) 调用链还原: @Autowired → Bean 实现
2. MyBatis Mapper → XML/注解 SQL 绑定
3. 抽象工厂模式识别: 接口 + 多实现 + @Conditional/@Profile/@Qualifier
4. 策略模式识别: 接口 + 多实现 + 条件选择
5. Spring 事件/上下文识别: @EventListener, ApplicationContext
6. Feign Client 远程调用识别
"""
import os
import re
from typing import Optional
from collections import defaultdict

from app.core.logger import get_logger

logger = get_logger("java_framework")


class JavaFrameworkAnalyzer:
    """Java 框架深度分析器"""

    def __init__(self, repo_path: str):
        self.repo_path = repo_path
        # 解析结果缓存
        self._symbols_by_name: dict[str, list[dict]] = defaultdict(list)
        self._symbols_by_kind: dict[str, list[dict]] = defaultdict(list)
        self._symbols_by_file: dict[str, list[dict]] = defaultdict(list)
        # Bean 注册表
        self._bean_registry: dict[str, dict] = {}  # bean_name -> symbol
        self._interface_implementations: dict[str, list[dict]] = defaultdict(list)
        # MyBatis Mapper → SQL
        self._mapper_methods: dict[str, dict] = {}  # "MapperName.method" -> sql info
        # Feign Client
        self._feign_clients: dict[str, dict] = {}  # client_name -> {url, methods}

    def analyze(self, all_symbols: list[dict]) -> dict:
        """
        执行框架分析，返回分析结果:
        - di_edges: Spring 依赖注入调用边
        - mapper_bindings: MyBatis Mapper 绑定
        - pattern_detections: 设计模式识别结果
        - feign_calls: Feign 远程调用
        """
        logger.info(f"开始 Java 框架分析, 共 {len(all_symbols)} 个符号")

        # 构建索引
        for sym in all_symbols:
            if sym.get("language") != "java":
                continue
            self._symbols_by_name[sym["name"]].append(sym)
            self._symbols_by_kind[sym["kind"]].append(sym)
            self._symbols_by_file[sym["file_path"]].append(sym)

        # 1. 构建 Bean 注册表
        self._build_bean_registry()

        # 2. 构建接口-实现映射
        self._build_interface_mapping()

        # 3. 解析 MyBatis Mapper SQL
        self._parse_mybatis_mappers()

        # 4. 识别 Feign Client
        self._parse_feign_clients()

        # 5. 生成 Spring DI 调用边
        di_edges = self._resolve_di_edges(all_symbols)

        # 6. 识别设计模式
        patterns = self._detect_design_patterns()

        # 7. 生成 Feign 调用边
        feign_calls = self._resolve_feign_calls(all_symbols)

        result = {
            "di_edges": di_edges,
            "mapper_bindings": dict(self._mapper_methods),
            "pattern_detections": patterns,
            "feign_calls": feign_calls,
        }

        logger.info(
            f"Java 框架分析完成: "
            f"DI边={len(di_edges)}, "
            f"Mapper绑定={len(self._mapper_methods)}, "
            f"模式={len(patterns)}, "
            f"Feign调用={len(feign_calls)}"
        )
        return result

    # ---- 1. Bean 注册表 ----

    def _build_bean_registry(self):
        """从 Spring 注解构建 Bean 注册表"""
        for sym in self._symbols_by_kind.get("class", []) + self._symbols_by_kind.get("abstract_class", []):
            anns = (sym.get("annotations") or "").split(",")
            tags = (sym.get("framework_tags") or "").split(",")

            # 有 Spring 注解的类就是 Bean
            spring_tags = {"spring_controller", "spring_service", "spring_repository",
                           "spring_component", "spring_configuration"}
            if spring_tags.intersection(set(t.strip() for t in tags)):
                bean_name = sym.get("bean_name") or self._default_bean_name(sym["name"])
                self._bean_registry[bean_name] = sym

        # @Mapper 接口也是 Bean（MyBatis 动态代理）
        for sym in self._symbols_by_kind.get("interface", []):
            tags = (sym.get("framework_tags") or "")
            if "mybatis_mapper" in tags:
                bean_name = self._default_bean_name(sym["name"])
                self._bean_registry[bean_name] = sym

        # @FeignClient 接口也是 Bean
        for sym in self._symbols_by_kind.get("interface", []):
            anns = sym.get("annotations") or ""
            if "FeignClient" in anns:
                bean_name = self._default_bean_name(sym["name"])
                self._bean_registry[bean_name] = sym

        # @Bean 方法
        for sym in self._symbols_by_kind.get("method", []):
            anns = (sym.get("annotations") or "")
            if "@Bean" in anns:
                bean_name = sym["name"]
                self._bean_registry[bean_name] = sym

    @staticmethod
    def _default_bean_name(class_name: str) -> str:
        """默认 Bean 名: 类名首字母小写"""
        if not class_name:
            return ""
        return class_name[0].lower() + class_name[1:]

    # ---- 2. 接口-实现映射 ----

    def _build_interface_mapping(self):
        """构建接口 -> 实现类的映射"""
        for sym in self._symbols_by_kind.get("class", []):
            impl = sym.get("implements_list") or ""
            for iface in impl.split(","):
                iface = iface.strip()
                if iface:
                    self._interface_implementations[iface].append(sym)

        # 抽象类 -> 子类
        for sym in self._symbols_by_kind.get("class", []):
            extends = sym.get("extends_name")
            if extends:
                self._interface_implementations[extends].append(sym)

    # ---- 3. MyBatis Mapper 解析 ----

    def _parse_mybatis_mappers(self):
        """解析 MyBatis Mapper 接口的 SQL 绑定"""
        # 全仓只扫描一次，收集所有 Mapper XML（namespace 短名 -> 文件内容）
        xml_by_namespace = self._scan_mapper_xmls()

        for sym in self._symbols_by_kind.get("interface", []):
            tags = (sym.get("framework_tags") or "")
            if "mybatis_mapper" not in tags:
                continue

            mapper_name = sym["name"]
            # 解析 Mapper 方法上的 SQL 注解
            for method_sym in self._symbols_by_name.get(sym["name"], []):
                pass  # Mapper 方法在 symbols 中以 method 形式存在

            # 遍历该 Mapper 文件中的方法符号
            for method in self._symbols_by_file.get(sym["file_path"], []):
                if method["kind"] != "method" or method.get("parent_name") != mapper_name:
                    continue
                method_name = method["name"]
                anns = method.get("annotations") or ""
                sql_type = None
                sql_content = None

                for sql_ann in ("@Select", "@Insert", "@Update", "@Delete"):
                    if sql_ann in anns:
                        sql_type = sql_ann[1:].lower()
                        # 提取 SQL 内容
                        m = re.search(rf'{sql_ann}\s*\(\s*"([^"]*)"', anns, re.DOTALL)
                        if m:
                            sql_content = m.group(1).strip()
                        break

                if sql_type:
                    self._mapper_methods[f"{mapper_name}.{method_name}"] = {
                        "mapper": mapper_name,
                        "method": method_name,
                        "sql_type": sql_type,
                        "sql": sql_content,
                        "file_path": method["file_path"],
                        "line": method["start_line"],
                    }

            # 从 XML Mapper 缓存中加载（单次全仓扫描的结果）
            xml_entry = xml_by_namespace.get(mapper_name)
            if xml_entry:
                xml_content, xml_rel_path = xml_entry
                self._extract_xml_statements(mapper_name, xml_content, xml_rel_path)

    def _scan_mapper_xmls(self) -> dict[str, tuple[str, str]]:
        """单次遍历仓库，收集所有 Mapper XML，按 namespace 短名索引: 短名 -> (内容, 相对路径)"""
        xml_by_namespace: dict[str, tuple[str, str]] = {}
        skip_dirs = {".git", "node_modules", "__pycache__", "target", "build"}
        for root, dirs, files in os.walk(self.repo_path):
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for filename in files:
                if not filename.endswith("Mapper.xml") and not filename.endswith("mapper.xml"):
                    continue
                xml_path = os.path.join(root, filename)
                try:
                    with open(xml_path, "r", encoding="utf-8", errors="ignore") as f:
                        content = f.read()
                except Exception:
                    continue

                ns_match = re.search(r'namespace\s*=\s*"([^"]+)"', content)
                if not ns_match:
                    continue
                # namespace 通常是全限定名，最后一段是 Mapper 名
                ns_short = ns_match.group(1).split(".")[-1]
                if ns_short not in xml_by_namespace:
                    xml_by_namespace[ns_short] = (
                        content,
                        os.path.relpath(xml_path, self.repo_path),
                    )
        return xml_by_namespace

    def _extract_xml_statements(self, mapper_name: str, content: str, xml_rel_path: str):
        """从 Mapper XML 内容中提取 SQL 语句绑定"""
        for tag in ("select", "insert", "update", "delete"):
            for m in re.finditer(
                rf'<{tag}\s+[^>]*id\s*=\s*"([^"]+)"[^>]*>(.*?)</{tag}>',
                content,
                re.DOTALL,
            ):
                method_id = m.group(1)
                sql_body = re.sub(r'<[^>]+>', '', m.group(2)).strip()
                key = f"{mapper_name}.{method_id}"
                if key not in self._mapper_methods:
                    self._mapper_methods[key] = {
                        "mapper": mapper_name,
                        "method": method_id,
                        "sql_type": tag,
                        "sql": sql_body[:500] if sql_body else None,
                        "file_path": xml_rel_path,
                        "line": 0,
                    }

    # ---- 4. Feign Client 解析 ----

    def _parse_feign_clients(self):
        """解析 @FeignClient 注解的接口"""
        for sym in self._symbols_by_kind.get("interface", []):
            anns = sym.get("annotations") or ""
            m = re.search(r'@FeignClient\s*\([^)]*name\s*=\s*"([^"]+)"', anns)
            if not m:
                # 尝试 value 属性
                m = re.search(r'@FeignClient\s*\(\s*"([^"]+)"', anns)
            if not m:
                # 尝试 url
                m = re.search(r'@FeignClient\s*\([^)]*url\s*=\s*"([^"]+)"', anns)

            if m:
                self._feign_clients[sym["name"]] = {
                    "name": sym["name"],
                    "target": m.group(1),
                    "file_path": sym["file_path"],
                    "methods": [],
                }

                # 收集 Feign 方法
                for method in self._symbols_by_file.get(sym["file_path"], []):
                    if method["kind"] == "method" and method.get("parent_name") == sym["name"]:
                        method_anns = method.get("annotations") or ""
                        http_method = None
                        path = None

                        for mapping_ann in ("@GetMapping", "@PostMapping", "@PutMapping", "@DeleteMapping", "@PatchMapping"):
                            if mapping_ann in method_anns:
                                http_method = mapping_ann.replace("Mapping", "").replace("@", "").upper()
                                pm = re.search(rf'{mapping_ann}\s*\(\s*(?:value\s*=\s*)?["\']([^"\']+)["\']', method_anns)
                                if pm:
                                    path = pm.group(1)
                                break

                        if "@RequestMapping" in method_anns:
                            http_method = "GET"
                            pm = re.search(r'@RequestMapping\s*\(\s*(?:value\s*=\s*)?["\']([^"\']+)["\']', method_anns)
                            if pm:
                                path = pm.group(1)

                        self._feign_clients[sym["name"]]["methods"].append({
                            "method_name": method["name"],
                            "http_method": http_method,
                            "path": path,
                            "signature": method.get("signature"),
                        })

    # ---- 5. Spring DI 调用边解析 ----

    def _resolve_di_edges(self, all_symbols: list[dict]) -> list[dict]:
        """
        解析 Spring 依赖注入调用边:
        - 构造器注入
        - @Autowired / @Resource 字段注入
        - @Bean 方法返回类型
        """
        edges = []

        for sym in all_symbols:
            if sym.get("language") != "java":
                continue
            if sym["kind"] not in ("method", "constructor", "field"):
                continue

            anns = sym.get("annotations") or ""

            # --- 构造器注入: 从参数类型推导依赖 ---
            if sym["kind"] == "constructor" and sym.get("signature"):
                param_types = self._extract_param_types(sym["signature"])
                for ptype in param_types:
                    bean_sym = self._find_bean_by_type(ptype)
                    if bean_sym:
                        edges.append({
                            "caller_name": sym.get("parent_name"),
                            "callee_name": bean_sym["name"],
                            "call_type": "spring_di",
                            "label": f"constructor:{ptype}",
                        })

            # --- @Autowired / @Resource 字段注入 ---
            if sym["kind"] == "field" and ("@Autowired" in anns or "@Resource" in anns or "@Inject" in anns):
                # 字段类型即依赖的 Bean 类型
                field_sig = sym.get("signature") or ""
                field_type = field_sig.split(":")[0] if ":" in field_sig else None
                if field_type:
                    # 检查 @Qualifier
                    qualifier = None
                    qm = re.search(r'@Qualifier\s*\(\s*"([^"]+)"', anns)
                    if qm:
                        qualifier = qm.group(1)

                    bean_sym = self._find_bean_by_type(field_type, qualifier)
                    if bean_sym:
                        edges.append({
                            "caller_name": sym.get("parent_name"),
                            "callee_name": bean_sym["name"],
                            "call_type": "spring_di",
                            "label": f"field:{field_type}",
                        })

            # --- @Bean 方法: 返回类型即 Bean 类型 ---
            if sym["kind"] == "method" and "@Bean" in anns:
                sig = sym.get("signature") or ""
                # 返回类型在 : 后面
                if ":" in sig:
                    return_type = sig.split(":")[-1]
                    # @Bean 方法内部可能调用其他 @Bean 方法
                    source = sym.get("code_snippet") or ""
                    for bean_name, bean_sym in self._bean_registry.items():
                        if bean_name in source and bean_name != sym["name"]:
                            edges.append({
                                "caller_name": sym["name"],
                                "callee_name": bean_sym["name"],
                                "call_type": "spring_di",
                                "label": f"@Bean:{return_type}",
                            })

        return edges

    def _find_bean_by_type(self, type_name: str, qualifier: Optional[str] = None) -> Optional[dict]:
        """根据类型和限定符查找 Bean"""
        # 优先使用 qualifier
        if qualifier and qualifier in self._bean_registry:
            return self._bean_registry[qualifier]

        # 通过类名匹配
        for bean_name, bean_sym in self._bean_registry.items():
            if bean_sym["name"] == type_name:
                return bean_sym

        # 通过接口实现查找
        impls = self._interface_implementations.get(type_name, [])
        if impls:
            # 有 @Primary 优先
            for impl in impls:
                anns = impl.get("annotations") or ""
                if "@Primary" in anns:
                    return impl
            # 否则返回第一个
            return impls[0]

        return None

    @staticmethod
    def _extract_param_types(signature: str) -> list[str]:
        """从方法签名中提取参数类型"""
        # signature 格式: methodName(Type1,Type2):ReturnType
        m = re.match(r'(?:<init>|\w+)\(([^)]*)\)', signature)
        if not m:
            return []
        params = m.group(1)
        if not params:
            return []
        return [p.strip() for p in params.split(",") if p.strip()]

    # ---- 6. 设计模式识别 ----

    def _detect_design_patterns(self) -> list[dict]:
        """识别常见设计模式"""
        patterns = []

        # 1. 抽象工厂 / 工厂方法模式
        patterns.extend(self._detect_factory_pattern())

        # 2. 策略模式
        patterns.extend(self._detect_strategy_pattern())

        # 3. 观察者模式 (Spring Event)
        patterns.extend(self._detect_observer_pattern())

        # 4. 模板方法模式
        patterns.extend(self._detect_template_pattern())

        return patterns

    def _detect_factory_pattern(self) -> list[dict]:
        """
        识别抽象工厂/工厂方法模式:
        - 接口/抽象类 + 多个实现 + @Conditional/@Profile/@Qualifier 选择
        - 或 *Factory 命名的类
        """
        results = []

        for iface_name, impls in self._interface_implementations.items():
            if len(impls) < 2:
                continue

            # 检查实现上是否有条件注解
            has_conditional = False
            for impl in impls:
                anns = impl.get("annotations") or ""
                if any(c in anns for c in ("@Conditional", "@Profile", "@ConditionalOnProperty",
                                            "@ConditionalOnBean", "@ConditionalOnClass",
                                            "@ConditionalOnMissingBean")):
                    has_conditional = True
                    break

            # 检查是否有 Factory 类
            has_factory = any(
                n.endswith("Factory") or n.endswith("Provider") or n.endswith("Creator")
                for n in self._symbols_by_name
            )

            if has_conditional or has_factory:
                impl_names = [impl["name"] for impl in impls]
                pattern_type = "abstract_factory" if has_conditional else "factory_method"
                results.append({
                    "pattern": pattern_type,
                    "interface": iface_name,
                    "implementations": impl_names,
                    "description": f"接口 {iface_name} 有 {len(impls)} 个实现: {', '.join(impl_names)}",
                })

        return results

    def _detect_strategy_pattern(self) -> list[dict]:
        """
        识别策略模式:
        - 接口 + 多实现 + 通过 @Qualifier 或 Map<String, Interface> 注入
        - 或接口名包含 Strategy / Handler / Processor
        """
        results = []

        strategy_keywords = ("Strategy", "Handler", "Processor", "Resolver", "Calculator", "Filter")

        for iface_name, impls in self._interface_implementations.items():
            if len(impls) < 2:
                continue

            # 通过命名判断
            is_strategy_by_name = any(kw in iface_name for kw in strategy_keywords)

            # 通过注入方式判断: 查找 Map<String, Xxx> 注入
            is_strategy_by_injection = False
            for sym in self._symbols_by_kind.get("field", []):
                sig = sym.get("signature") or ""
                anns = sym.get("annotations") or ""
                if iface_name in sig and "Map" in sig and ("@Autowired" in anns or "@Resource" in anns):
                    is_strategy_by_injection = True
                    break

            if is_strategy_by_name or is_strategy_by_injection:
                impl_names = [impl["name"] for impl in impls]
                results.append({
                    "pattern": "strategy",
                    "interface": iface_name,
                    "implementations": impl_names,
                    "description": f"策略接口 {iface_name} 有 {len(impls)} 个策略实现: {', '.join(impl_names)}",
                })

        return results

    def _detect_observer_pattern(self) -> list[dict]:
        """
        识别观察者模式 (Spring Event):
        - @EventListener / @TransactionalEventListener
        - ApplicationEventPublisher
        """
        results = []

        # 查找事件监听器
        listeners = []
        publishers = []

        for sym in self._symbols_by_kind.get("method", []):
            anns = sym.get("annotations") or ""
            if "@EventListener" in anns or "@TransactionalEventListener" in anns:
                listeners.append(sym)
            # 发布事件
            source = sym.get("code_snippet") or ""
            if "ApplicationEventPublisher" in source or "publishEvent" in source:
                publishers.append(sym)

        if listeners:
            listener_names = [f"{l.get('parent_name')}.{l['name']}" for l in listeners]
            results.append({
                "pattern": "observer",
                "interface": "ApplicationEvent",
                "implementations": listener_names,
                "description": f"发现 {len(listeners)} 个事件监听器: {', '.join(listener_names)}",
            })

        return results

    def _detect_template_pattern(self) -> list[dict]:
        """
        识别模板方法模式:
        - 抽象类定义模板方法，子类实现具体步骤
        """
        results = []

        for sym in self._symbols_by_kind.get("abstract_class", []):
            abstract_name = sym["name"]
            impls = self._interface_implementations.get(abstract_name, [])
            if not impls:
                continue

            # 检查抽象类中是否有抽象方法
            abstract_methods = []
            for method in self._symbols_by_file.get(sym["file_path"], []):
                if method["kind"] == "abstract_method" and method.get("parent_name") == abstract_name:
                    abstract_methods.append(method["name"])

            if abstract_methods and impls:
                impl_names = [impl["name"] for impl in impls]
                results.append({
                    "pattern": "template_method",
                    "interface": abstract_name,
                    "implementations": impl_names,
                    "description": f"抽象类 {abstract_name} 定义模板，{len(impls)} 个子类实现: {', '.join(impl_names)}",
                })

        return results

    # ---- 7. Feign 调用边 ----

    def _resolve_feign_calls(self, all_symbols: list[dict]) -> list[dict]:
        """生成 Feign Client 调用边"""
        edges = []

        for client_name, client_info in self._feign_clients.items():
            # 查找注入了该 Feign Client 的类
            for sym in self._symbols_by_kind.get("field", []):
                sig = sym.get("signature") or ""
                anns = sym.get("annotations") or ""
                if client_name in sig and ("@Autowired" in anns or "@Resource" in anns):
                    caller_class = sym.get("parent_name")
                    for method_info in client_info.get("methods", []):
                        edges.append({
                            "caller_name": caller_class,
                            "callee_name": f"{client_name}.{method_info['method_name']}",
                            "call_type": "spring_feign",
                            "label": f"{method_info.get('http_method', 'GET')} {method_info.get('path', '')}",
                        })

        return edges
