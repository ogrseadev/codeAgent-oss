"""
Java 双引擎解析器: JavaParser (javalang) + Spoon

架构设计:
- JavaParser 引擎 (javalang): 快速语法解析，提取类/接口/枚举/方法/字段/注解/继承等基础符号
- Spoon 引擎: 深度语义分析，通过 Spoon Java 进程执行类型解析、完整调用图、Spring 注入链路

双引擎融合策略:
1. Phase 1 (JavaParser): 快速扫描所有 .java 文件，生成基础 Symbol 列表
2. Phase 2 (Spoon): 增量深度分析，补充类型解析、调用关系、框架语义信息
3. 合并: 以 JavaParser 结果为基础，Spoon 结果做增量补充和修正
"""

import glob
import os
import re
from typing import Optional
from pathlib import Path

from app.core.parser.base_parser import BaseParser
from app.core.logger import get_logger

logger = get_logger("java_dual_engine")


class JavaParserEngine:
    """JavaParser 引擎 (基于 javalang) — 快速语法扫描"""

    # --- Lombok 注解 -> 隐式生成的方法 ---
    LOMBOK_ANNOTATIONS = {
        "@Data": ["equals", "hashCode", "toString", "canEqual"],
        "@Getter": [],
        "@Setter": [],
        "@Builder": ["builder"],
        "@AllArgsConstructor": [],
        "@NoArgsConstructor": [],
        "@RequiredArgsConstructor": [],
        "@Value": ["equals", "hashCode", "toString"],
        "@With": [],
        "@Slf4j": ["log"],
    }

    # --- Spring 注解 -> 框架标签 ---
    SPRING_ANNOTATIONS = {
        "@RestController": "spring_controller",
        "@Controller": "spring_controller",
        "@Service": "spring_service",
        "@Repository": "spring_repository",
        "@Component": "spring_component",
        "@Configuration": "spring_configuration",
        "@Bean": "spring_bean",
        "@Autowired": "spring_autowired",
        "@Resource": "spring_resource",
        "@Inject": "spring_inject",
        "@Qualifier": "spring_qualifier",
        "@Value": "spring_value",
        "@Scope": "spring_scope",
        "@Profile": "spring_profile",
        "@Conditional": "spring_conditional",
        "@Mapper": "mybatis_mapper",
        "@FeignClient": "spring_feign",
        "@RequestMapping": "spring_endpoint",
        "@GetMapping": "spring_endpoint",
        "@PostMapping": "spring_endpoint",
        "@PutMapping": "spring_endpoint",
        "@DeleteMapping": "spring_endpoint",
        "@PatchMapping": "spring_endpoint",
        # --- Dubbo RPC ---
        "@DubboService": "dubbo_rpc",
        "@DubboReference": "dubbo_rpc",
        # --- MyBatis-Plus ---
        "@TableName": "mybatis_plus",
        "@TableId": "mybatis_plus",
        "@TableField": "mybatis_plus",
        # --- 事务 / JUnit 等常用 ---
        "@Transactional": "spring_transactional",
        "@ExceptionHandler": "spring_exception_handler",
        "@RestControllerAdvice": "spring_exception_handler",
        "@ControllerAdvice": "spring_exception_handler",
    }

    MYBATIS_ANNOTATIONS = {
        "@Select", "@Insert", "@Update", "@Delete", "@Result", "@Results", "@One", "@Many",
    }

    def parse_file(self, file_path: str, rel_path: str, repo_id: int) -> list[dict]:
        """使用 javalang 解析单个 Java 文件，返回符号列表"""
        import javalang

        source = self._read_file(file_path)
        if not source:
            return []

        try:
            cu = javalang.parse.parse(source)
        except (javalang.parser.JavaSyntaxError, Exception) as e:
            logger.debug(f"JavaParser 解析失败 {rel_path}: {e}")
            return []

        symbols = []
        package = cu.package.name if cu.package else ""
        # 源码按行切分一次，全流程复用，避免逐方法重复 split
        lines = source.split("\n")

        # 遍历类型声明（class/interface/enum/annotation）
        if cu.types:
            for type_decl in cu.types:
                self._process_type_declaration(
                    type_decl, rel_path, repo_id, package, lines, symbols
                )

        logger.debug(f"JavaParser 解析完成 {rel_path}: 共提取 {len(symbols)} 个符号")
        return symbols

    def _process_type_declaration(self, type_decl, rel_path: str, repo_id: int, package: str, lines: list[str], symbols):
        """处理类型声明 (class/interface/enum/@interface)"""
        import javalang.tree

        # 确定类型和名称
        type_name = type_decl.name
        if isinstance(type_decl, javalang.tree.ClassDeclaration):
            kind = "class"
            modifiers = type_decl.modifiers or []
            if "abstract" in modifiers:
                kind = "abstract_class"
        elif isinstance(type_decl, javalang.tree.InterfaceDeclaration):
            kind = "interface"
            modifiers = type_decl.modifiers or []
        elif isinstance(type_decl, javalang.tree.EnumDeclaration):
            kind = "enum"
            modifiers = type_decl.modifiers or []
        elif isinstance(type_decl, javalang.tree.AnnotationDeclaration):
            kind = "annotation"
            modifiers = type_decl.modifiers or []
        else:
            kind = "class"
            modifiers = getattr(type_decl, 'modifiers', []) or []

        # 提取注解
        annotations = self._extract_annotations_javalang(type_decl)
        # 提取 implements
        implements_list = self._extract_implements_javalang(type_decl)
        # 提取 extends
        extends_name = self._extract_extends_javalang(type_decl)
        # 框架标签
        framework_tags = self._detect_framework_tags(annotations)
        # Bean 名称
        bean_name = self._extract_bean_name(annotations, type_name)

        # Mapper / Feign 标签增强（_detect_framework_tags 已处理基础标签，此处补充不重复的增强标签）
        existing_tags = set((framework_tags or "").split(",")) if framework_tags else set()
        if kind == "interface":
            if any(a.startswith("@Mapper") for a in annotations):
                if "mybatis_mapper" not in existing_tags:
                    framework_tags = (framework_tags + ",mybatis_mapper").strip(",") if framework_tags else "mybatis_mapper"
            if any(a.startswith("@FeignClient") for a in annotations):
                if "spring_feign" not in existing_tags:
                    framework_tags = (framework_tags + ",spring_feign").strip(",") if framework_tags else "spring_feign"

        # 行号（javalang 提供 position）
        start_line = type_decl.position.line if type_decl.position else 1
        # end_line 需要估算（javalang 不直接提供）
        end_line = self._estimate_end_line(lines, start_line)

        # 全限定名
        fqn = f"{package}.{type_name}" if package else type_name

        symbols.append({
            "repo_id": repo_id,
            "name": type_name,
            "kind": kind,
            "file_path": rel_path,
            "start_line": start_line,
            "end_line": end_line,
            "code_snippet": self.get_code_snippet(lines, start_line, end_line),
            "language": "java",
            "parent_name": None,
            "annotations": ",".join(annotations) if annotations else None,
            "modifiers": ",".join(modifiers) if modifiers else None,
            "implements_list": ",".join(implements_list) if implements_list else None,
            "extends_name": extends_name,
            "framework_tags": framework_tags if framework_tags else None,
            "bean_name": bean_name,
            "signature": None,
            "description": self._extract_doc_description(getattr(type_decl, "documentation", None)),
            # 双引擎扩展字段
            "_fqn": fqn,
            "_package": package,
        })

        # 提取方法
        self._process_methods(type_decl, rel_path, repo_id, package, type_name, lines, symbols)

        # 提取字段
        self._process_fields(type_decl, rel_path, repo_id, package, type_name, lines, symbols)

        # 处理内部类
        if hasattr(type_decl, 'body') and type_decl.body:
            for member in type_decl.body:
                if isinstance(member, (javalang.tree.ClassDeclaration,
                                       javalang.tree.InterfaceDeclaration,
                                       javalang.tree.EnumDeclaration,
                                       javalang.tree.AnnotationDeclaration)):
                    self._process_type_declaration(
                        member, rel_path, repo_id, package, lines, symbols
                    )

        # Lombok 展开在 parse_file 外部统一处理

    def _process_methods(self, type_decl, rel_path: str, repo_id: int, package: str, parent_name: str, lines: list[str], symbols):
        """提取方法和构造方法"""
        import javalang.tree

        # 构造方法
        if hasattr(type_decl, 'constructors') and type_decl.constructors:
            for constructor in type_decl.constructors:
                self._process_constructor(constructor, rel_path, repo_id, package, parent_name, lines, symbols)

        # 方法
        if hasattr(type_decl, 'methods') and type_decl.methods:
            for method in type_decl.methods:
                self._process_method(method, rel_path, repo_id, package, parent_name, lines, symbols)

    def _extract_doc_description(self, documentation: str | None) -> str | None:
        """从 javalang documentation（Javadoc 原文）提取首段描述

        去除注释标记后，取首个 @param/@return 等块标签前的描述文本。
        """
        if not documentation:
            return None
        desc_lines: list[str] = []
        for raw in documentation.splitlines():
            text = raw.strip().lstrip('/*').lstrip('*').rstrip('*/').rstrip('*').strip()
            if text.startswith('@'):
                break  # 块标签：首段描述结束
            if text:
                desc_lines.append(text)
        desc = ' '.join(desc_lines).strip()
        return desc or None

    def _process_method(self, method, rel_path: str, repo_id: int, package: str, parent_name: str, lines: list[str], symbols):
        """处理方法声明"""
        modifiers = method.modifiers or []
        annotations = self._extract_annotations_javalang(method)
        signature = self._build_method_signature(method)

        kind = "method"
        if "abstract" in modifiers:
            kind = "abstract_method"
        if "default" in modifiers:
            kind = "default_method"

        # 判断父类是否为 Mapper 接口
        parent_is_mapper = any(a.startswith("@Mapper") for a in annotations)

        framework_tags = self._detect_framework_tags(annotations, parent_is_mapper=parent_is_mapper)

        # MyBatis SQL 类型检测
        if parent_is_mapper:
            existing_sql_tags = set((framework_tags or "").split(","))
            for ann in annotations:
                base = ann.split("(")[0]
                if base in self.MYBATIS_ANNOTATIONS:
                    tag = f"mybatis_{base[1:].lower()}"
                    if tag not in existing_sql_tags:
                        framework_tags = (framework_tags + "," + tag).strip(",") if framework_tags else tag
                        existing_sql_tags.add(tag)

        start_line = method.position.line if method.position else 1
        end_line = self._estimate_method_end_line(lines, start_line)

        symbols.append({
            "repo_id": repo_id,
            "name": method.name,
            "kind": kind,
            "file_path": rel_path,
            "start_line": start_line,
            "end_line": end_line,
            # 方法片段放大到 200 行，保证完整方法体内的调用提取与接收者类型推断
            "code_snippet": self.get_code_snippet(lines, start_line, end_line, max_lines=200),
            "language": "java",
            "parent_name": parent_name,
            "annotations": ",".join(annotations) if annotations else None,
            "modifiers": ",".join(modifiers) if modifiers else None,
            "implements_list": None,
            "extends_name": None,
            "framework_tags": framework_tags if framework_tags else None,
            "bean_name": None,
            "signature": signature,
            "description": self._extract_doc_description(getattr(method, "documentation", None)),
        })

    def _process_constructor(self, constructor, rel_path: str, repo_id: int, package: str, parent_name: str, lines: list[str], symbols):
        """处理构造方法"""
        modifiers = constructor.modifiers or []
        annotations = self._extract_annotations_javalang(constructor)
        signature = self._build_constructor_signature(constructor, parent_name)

        start_line = constructor.position.line if constructor.position else 1
        end_line = self._estimate_method_end_line(lines, start_line)

        symbols.append({
            "repo_id": repo_id,
            "name": "<init>",
            "kind": "constructor",
            "file_path": rel_path,
            "start_line": start_line,
            "end_line": end_line,
            "code_snippet": self.get_code_snippet(lines, start_line, end_line),
            "language": "java",
            "parent_name": parent_name,
            "annotations": ",".join(annotations) if annotations else None,
            "modifiers": ",".join(modifiers) if modifiers else None,
            "implements_list": None,
            "extends_name": None,
            "framework_tags": None,
            "bean_name": None,
            "signature": signature,
            "description": self._extract_doc_description(getattr(constructor, "documentation", None)),
        })

    def _process_fields(self, type_decl, rel_path: str, repo_id: int, package: str, parent_name: str, lines: list[str], symbols):
        """提取字段定义（用于 Lombok 生成方法推导）"""
        if not hasattr(type_decl, 'fields') or not type_decl.fields:
            return

        for field_decl in type_decl.fields:
            modifiers = field_decl.modifiers or []
            annotations = self._extract_annotations_javalang(field_decl)
            field_type = self._get_type_name(field_decl.type) if field_decl.type else None

            for declarator in field_decl.declarators:
                start_line = field_decl.position.line if field_decl.position else 1
                symbols.append({
                    "repo_id": repo_id,
                    "name": declarator.name,
                    "kind": "field",
                    "file_path": rel_path,
                    "start_line": start_line,
                    "end_line": start_line,
                    "code_snippet": None,
                    "language": "java",
                    "parent_name": parent_name,
                    "annotations": ",".join(annotations) if annotations else None,
                    "modifiers": ",".join(modifiers) if modifiers else None,
                    "implements_list": None,
                    "extends_name": None,
                    "framework_tags": None,
                    "bean_name": None,
                    "signature": f"{field_type}:{declarator.name}" if field_type else None,
                })

    # ---- javalang 注解提取 ----

    def _extract_annotations_javalang(self, node) -> list[str]:
        """从 javalang 节点提取注解列表"""
        import javalang.tree

        annotations = []
        if not hasattr(node, 'annotations') or not node.annotations:
            return annotations
        for ann in node.annotations:
            ann_str = f"@{ann.name}"
            # 提取注解参数
            # javalang 的 Annotation.element 可以是:
            # - None (标记注解: @Override)
            # - 单个元素 (ElementValue): @RequestMapping("/api")
            # - ElementArrayInitializer: @RequestMapping({"/api", "/v2"})
            # - list of ElementValuePair: @RequestMapping(value="/api", method=RequestMethod.GET)
            if hasattr(ann, 'element') and ann.element is not None:
                elem_str = self._annotation_element_to_str(ann.element)
                if elem_str:
                    ann_str += f"({elem_str})"
            annotations.append(ann_str)
        return annotations

    def _annotation_element_to_str(self, element) -> str:
        """将 javalang 注解元素转为字符串"""
        import javalang.tree

        if isinstance(element, str):
            return f'"{element}"'
        if isinstance(element, (int, float)):
            return str(element)
        if isinstance(element, bool):
            return str(element)
        if isinstance(element, list):
            # ElementArrayInitializer 或列表
            items = [self._annotation_element_to_str(e) for e in element]
            return "{" + ", ".join(items) + "}" if len(items) > 1 else (items[0] if items else "")
        if isinstance(element, javalang.tree.Literal):
            # 字符串/数字字面量: "abc", 123, true 等
            return str(element.value) if hasattr(element, 'value') else str(element)
        if isinstance(element, javalang.tree.MemberReference):
            # 枚举引用: RequestMethod.GET
            return str(element.member) if hasattr(element, 'member') else str(element)
        if isinstance(element, javalang.tree.This):
            return "this"
        if isinstance(element, javalang.tree.MethodInvocation):
            return str(element) if element else ""
        if isinstance(element, javalang.tree.ClassReference):
            # 类字面量: Exception.class（.type 是 ReferenceType，取类名）
            ref = element.type
            if ref is not None and hasattr(ref, 'name'):
                return f"{ref.name}.class"
            return str(ref) if ref is not None else ""
        # ReferenceType 直接作为元素出现（数组参数等场景）
        if isinstance(element, javalang.tree.ReferenceType):
            name = getattr(element, 'name', None)
            return f"{name}.class" if name else str(element)
        # ElementValuePair 列表 (命名参数)
        if isinstance(element, javalang.tree.ElementValuePair):
            name = element.name if hasattr(element, 'name') else ""
            value = self._annotation_element_to_str(element.value) if hasattr(element, 'value') else ""
            return f"{name}={value}" if name else value
        # 回退: 尝试获取 value 属性
        if hasattr(element, 'value'):
            return self._annotation_element_to_str(element.value)
        return str(element) if element is not None else ""

    # ---- javalang 类型信息提取 ----

    def _extract_implements_javalang(self, type_decl) -> list[str]:
        """从 javalang 类型声明中提取 implements 列表"""
        interfaces = []
        if hasattr(type_decl, 'implements') and type_decl.implements:
            for impl in type_decl.implements:
                interfaces.append(self._get_type_name(impl))
        return interfaces

    def _extract_extends_javalang(self, type_decl) -> Optional[str]:
        """从 javalang 类型声明中提取 extends 父类名

        类的 extends 是单个类型引用；接口的 extends 是列表（多继承），逗号拼接。
        """
        if hasattr(type_decl, 'extends') and type_decl.extends:
            ext = type_decl.extends
            if isinstance(ext, list):
                names = [self._get_type_name(t) for t in ext]
                return ",".join(n for n in names if n) or None
            return self._get_type_name(ext)
        return None

    def _get_type_name(self, type_ref) -> str:
        """从 javalang 类型引用中获取类型名称"""
        if isinstance(type_ref, str):
            return type_ref
        if hasattr(type_ref, 'name'):
            name = type_ref.name
            # 处理泛型
            if hasattr(type_ref, 'arguments') and type_ref.arguments:
                args = []
                for arg in type_ref.arguments:
                    if hasattr(arg, 'type'):
                        args.append(self._get_type_name(arg.type))
                    elif isinstance(arg, str):
                        args.append(arg)
                if args:
                    name += f"<{', '.join(args)}>"
            return name
        return str(type_ref)

    def _build_method_signature(self, method) -> str:
        """构建方法签名: methodName(ParamType):ReturnType"""
        name = method.name
        # 返回类型
        return_type = "void"
        if method.return_type:
            return_type = self._get_type_name(method.return_type)
        # 参数
        param_types = []
        if method.parameters:
            for param in method.parameters:
                if param.type:
                    param_types.append(self._get_type_name(param.type))
        return f"{name}({','.join(param_types)}):{return_type}"

    def _build_constructor_signature(self, constructor, class_name) -> str:
        """构建构造方法签名"""
        param_types = []
        if constructor.parameters:
            for param in constructor.parameters:
                if param.type:
                    param_types.append(self._get_type_name(param.type))
        return f"<init>({','.join(param_types)})"

    # ---- 行号估算 ----

    def _estimate_end_line(self, lines: list[str], start_line: int) -> int:
        """估算类型声明的结束行号"""
        brace_count = 0
        found_open = False
        for i in range(start_line - 1, len(lines)):
            for ch in lines[i]:
                if ch == '{':
                    brace_count += 1
                    found_open = True
                elif ch == '}':
                    brace_count -= 1
            if found_open and brace_count <= 0:
                return i + 1
        return len(lines)

    def _estimate_method_end_line(self, lines: list[str], start_line: int) -> int:
        """估算方法的结束行号"""
        brace_count = 0
        found_open = False
        for i in range(start_line - 1, len(lines)):
            for ch in lines[i]:
                if ch == '{':
                    brace_count += 1
                    found_open = True
                elif ch == '}':
                    brace_count -= 1
            if found_open and brace_count <= 0:
                return i + 1
        # 如果是抽象方法或接口方法（没有花括号）
        if start_line - 1 < len(lines):
            line = lines[start_line - 1]
            if ';' in line and '{' not in line:
                return start_line
        return start_line + 1

    # ---- 框架标签 / Bean 名称 / Lombok (复用旧逻辑) ----

    def _detect_framework_tags(self, annotations, parent_is_mapper=False) -> Optional[str]:
        """根据注解检测框架标签"""
        tags = []
        seen = set()
        for ann in annotations:
            base_ann = ann.split("(")[0]
            if base_ann in self.SPRING_ANNOTATIONS:
                tag = self.SPRING_ANNOTATIONS[base_ann]
                if tag not in seen:
                    tags.append(tag)
                    seen.add(tag)
            if parent_is_mapper and base_ann in self.MYBATIS_ANNOTATIONS:
                tag = f"mybatis_{base_ann[1:].lower()}"
                if tag not in seen:
                    tags.append(tag)
                    seen.add(tag)
        return ",".join(tags) if tags else None

    def _extract_bean_name(self, annotations, default_name) -> Optional[str]:
        """从注解中提取 Spring Bean 名称"""
        for ann in annotations:
            base = ann.split("(")[0]
            if base in ("@Service", "@Component", "@Repository", "@RestController",
                        "@Controller", "@Configuration", "@Bean"):
                if "(" in ann:
                    m = re.search(r'[\("]([^"]+)[\)""]', ann)
                    if m:
                        return m.group(1)
                return default_name[0].lower() + default_name[1:] if default_name else None
        return None

    @staticmethod
    def _read_file(file_path: str) -> Optional[str]:
        try:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                return f.read()
        except Exception:
            return None

    @staticmethod
    def get_code_snippet(lines: list[str], start_line: int, end_line: int, max_lines: int = 30) -> str:
        start = max(0, start_line - 1)
        end = min(len(lines), end_line)
        snippet_lines = lines[start:end]
        if len(snippet_lines) > max_lines:
            snippet_lines = snippet_lines[:max_lines]
            snippet_lines.append(f"  ... ({end - start - max_lines} more lines)")
        return "\n".join(snippet_lines)


class SpoonEngine:
    """Spoon 引擎 — 深度语义分析

    通过启动 Spoon Java 进程执行深度分析:
    - 类型解析 (全限定名 → 精确引用)
    - Spring 依赖注入完整链路
    - MyBatis Mapper ↔ XML 精确绑定
    - Lambda / Stream / 匿名类调用追踪

    Spoon 引擎作为可选增量分析，需要 Java 运行环境。
    当 Java 环境不可用时，优雅降级为仅 JavaParser 引擎。
    """

    _analyzer_dir = Path(__file__).resolve().parents[4] / "spoon-analyzer"
    # Maven builds into target; distribution images install the jar in the parent directory.
    SPOON_ANALYZER_JAR = str(_analyzer_dir / "target" / "spoon-analyzer.jar"
                             if (_analyzer_dir / "target" / "spoon-analyzer.jar").is_file()
                             else _analyzer_dir / "spoon-analyzer.jar")

    def __init__(self, repo_path: str):
        # 转绝对路径：repo_service 传入的可能是相对路径（如 ../repo_storage/16_xxx），
        # subprocess cwd 与 --source 的相对路径双重解析会指向错误目录
        self.repo_path = os.path.abspath(repo_path)
        self._java_cmd = self._resolve_java()
        self._java_available = self._java_cmd is not None

    def _resolve_java(self) -> Optional[str]:
        """解析 java 可执行文件路径: JAVA_HOME → PATH → Homebrew/系统 JDK 目录探测

        macOS 下 /usr/bin/java 是桩程序（未注册 JVM 时执行失败），
        Homebrew keg-only 安装的 JDK 不会链接到 PATH，需要显式探测。
        """
        import shutil
        import subprocess

        def _usable(candidate: str) -> bool:
            try:
                r = subprocess.run([candidate, "-version"], capture_output=True, timeout=5)
                return r.returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                return False

        # 1. JAVA_HOME 环境变量
        java_home = os.environ.get("JAVA_HOME")
        if java_home:
            candidate = os.path.join(java_home, "bin", "java")
            if os.path.isfile(candidate) and _usable(candidate):
                return candidate

        # 2. PATH 中的 java（验证可执行，排除 macOS 桩程序）
        found = shutil.which("java")
        if found and _usable(found):
            return found

        # 3. Homebrew (Apple Silicon / Intel) 与系统 JDK 目录探测
        candidates: list[str] = []
        for base in ("/opt/homebrew/opt", "/usr/local/opt"):
            if os.path.isdir(base):
                jdk_entries = [e for e in os.listdir(base) if e.startswith("openjdk")]
                # 按版本号降序，优先使用较新的 JDK
                jdk_entries.sort(key=lambda e: (len(e), e), reverse=True)
                for entry in jdk_entries:
                    candidates.append(
                        os.path.join(base, entry, "libexec", "openjdk.jdk",
                                     "Contents", "Home", "bin", "java")
                    )
        candidates += sorted(
            glob.glob("/Library/Java/JavaVirtualMachines/*/Contents/Home/bin/java"),
            reverse=True,
        )
        for candidate in candidates:
            if os.path.isfile(candidate) and _usable(candidate):
                return candidate

        logger.info("Java 运行环境不可用，Spoon 引擎将跳过")
        return None

    def is_available(self) -> bool:
        """Spoon 引擎是否可用"""
        return self._java_available and os.path.exists(self.SPOON_ANALYZER_JAR)

    def analyze(self, all_symbols: list[dict], source_files: list[str] | None = None) -> dict:
        """执行 Spoon 深度分析，返回增量语义信息

        Returns:
            {
                "type_resolutions": {simple_name: fqn},  # 类型精确解析
                "call_edges": [{caller_fqn, callee_fqn, call_type, label}],
                "spring_di_edges": [{caller_fqn, callee_fqn, injection_type}],
                "mybatis_bindings": [{mapper_fqn, method, sql_type, sql}],
            }
        """
        if not self.is_available():
            logger.info("Spoon 引擎不可用，跳过深度分析")
            return self._empty_result("缺少 Java 运行时或分析器 JAR")

        import subprocess
        import json
        import tempfile

        # 文件清单与后端索引保持一致；兼容直接传入符号列表的调用方。
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(source_files if source_files is not None else all_symbols, f)
            input_file = f.name

        try:
            result = subprocess.run(
                [
                    self._java_cmd, "-jar", self.SPOON_ANALYZER_JAR,
                    "--source", self.repo_path,
                    "--source-files" if source_files is not None else "--symbols", input_file,
                ],
                capture_output=True, text=True, timeout=300,
                cwd=self.repo_path,
            )

            if result.returncode != 0:
                lines = result.stderr.splitlines()
                failure = next((line for line in reversed(lines) if line.startswith(
                    ("Caused by:", "Exception in thread")
                )), "")
                logger.warning("Spoon 分析失败 (exit=%s): %s", result.returncode,
                               (failure or result.stderr[-500:])[:500])
                return self._empty_result("分析器退出异常")

            return json.loads(result.stdout)

        except subprocess.TimeoutExpired:
            logger.warning("Spoon 分析超时（300s）")
            return self._empty_result("分析超时")
        except json.JSONDecodeError as e:
            logger.warning(f"Spoon 分析结果解析失败: {e}")
            return self._empty_result("分析器输出无效")
        except Exception as e:
            logger.warning(f"Spoon 分析异常: {e}")
            return self._empty_result("分析器运行异常")
        finally:
            try:
                os.unlink(input_file)
            except OSError:
                pass

    def _empty_result(self, reason: str) -> dict:
        return {
            "degraded_reason": reason,
            "type_resolutions": {},
            "call_edges": [],
            "spring_di_edges": [],
            "mybatis_bindings": [],
            "branch_conditions": [],
        }


class LombokExpander:
    """Lombok 隐式方法展开器"""

    LOMBOK_ANNOTATIONS = {
        "@Data": ["equals", "hashCode", "toString", "canEqual"],
        "@Getter": [],
        "@Setter": [],
        "@Builder": ["builder"],
        "@AllArgsConstructor": [],
        "@NoArgsConstructor": [],
        "@RequiredArgsConstructor": [],
        "@Value": ["equals", "hashCode", "toString"],
        "@With": [],
        "@Slf4j": ["log"],
        "@EqualsAndHashCode": ["equals", "hashCode"],
        "@Log": ["log"],
        "@Log4j2": ["log"],
        "@CommonsLog": ["log"],
    }

    # 类字面量 log 字段的类型
    _LOGGER_TYPES = {
        "@Slf4j": "Logger",
        "@Log": "Log",
        "@Log4j2": "Logger",
        "@CommonsLog": "Log",
    }

    @classmethod
    def expand(cls, symbols: list[dict]) -> list[dict]:
        """根据 Lombok 注解为类隐式生成 getter/setter/builder 等方法符号"""
        class_lombok_fields = {}

        # 收集所有带 Lombok 注解的类及其字段
        for sym in symbols:
            if sym["kind"] in ("class", "abstract_class"):
                anns = (sym.get("annotations") or "").split(",")
                # 按注解 base 名匹配（@Slf4j(topic = "x") -> @Slf4j），支持带参注解
                lombok_anns = [
                    a.split("(", 1)[0].strip()
                    for a in anns
                    if a.split("(", 1)[0].strip() in cls.LOMBOK_ANNOTATIONS
                ]
                if not lombok_anns:
                    continue
                class_lombok_fields[sym["name"]] = {
                    "symbol": sym,
                    "lombok_annotations": list(dict.fromkeys(lombok_anns)),
                    "fields": [],
                }

        # 收集属于这些类的字段
        for sym in symbols:
            if sym["kind"] != "field" or not sym.get("parent_name"):
                continue
            parent = sym["parent_name"]
            if parent not in class_lombok_fields:
                continue
            class_lombok_fields[parent]["fields"].append(sym)

        # 为每个 Lombok 类生成隐式方法
        generated = []
        for class_name, info in class_lombok_fields.items():
            parent_sym = info["symbol"]
            lombok_anns = info["lombok_annotations"]
            fields = info["fields"]
            # 原始注解文本（含参数），用于检测 @Accessors(chain = true) / @Slf4j(topic = "...")
            raw_anns = (parent_sym.get("annotations") or "")

            has_data = any(a in ("@Data", "@Value") for a in lombok_anns)
            has_getter = has_data or "@Getter" in lombok_anns
            has_setter = has_data or "@Setter" in lombok_anns
            has_builder = "@Builder" in lombok_anns
            has_all_args = has_data or "@AllArgsConstructor" in lombok_anns
            has_eqhc = has_data or "@EqualsAndHashCode" in lombok_anns

            # @Accessors(chain = true): setter 返回 this 而非 void
            chain_setter = bool(
                re.search(r"@Accessors\s*\(\s*(?:[^)]*\b)?chain\s*=\s*true", raw_anns)
            )

            repo_id = parent_sym["repo_id"]
            rel_path = parent_sym["file_path"]

            for field in fields:
                field_name = field["name"]
                field_type = (field.get("signature") or "").split(":")[0] if field.get("signature") else "Object"
                capitalized = field_name[0].upper() + field_name[1:] if field_name else ""

                if has_getter:
                    generated.append({
                        "repo_id": repo_id,
                        "name": f"get{capitalized}",
                        "kind": "method",
                        "file_path": rel_path,
                        "start_line": parent_sym["start_line"],
                        "end_line": parent_sym["end_line"],
                        "code_snippet": None,
                        "language": "java",
                        "parent_name": class_name,
                        "annotations": "@lombok.Generated",
                        "modifiers": "public",
                        "implements_list": None,
                        "extends_name": None,
                        "framework_tags": "lombok_getter",
                        "bean_name": None,
                        "signature": f"get{capitalized}():{field_type}",
                    })

                if has_setter and "@Value" not in lombok_anns:
                    setter_ret = class_name if chain_setter else "void"
                    generated.append({
                        "repo_id": repo_id,
                        "name": f"set{capitalized}",
                        "kind": "method",
                        "file_path": rel_path,
                        "start_line": parent_sym["start_line"],
                        "end_line": parent_sym["end_line"],
                        "code_snippet": None,
                        "language": "java",
                        "parent_name": class_name,
                        "annotations": "@lombok.Generated",
                        "modifiers": "public",
                        "implements_list": None,
                        "extends_name": None,
                        "framework_tags": "lombok_setter",
                        "bean_name": None,
                        "signature": f"set{capitalized}({field_type}):{setter_ret}",
                    })

            # @Builder: builder() 静态方法
            if has_builder:
                generated.append({
                    "repo_id": repo_id,
                    "name": "builder",
                    "kind": "method",
                    "file_path": rel_path,
                    "start_line": parent_sym["start_line"],
                    "end_line": parent_sym["end_line"],
                    "code_snippet": None,
                    "language": "java",
                    "parent_name": class_name,
                    "annotations": "@lombok.Generated",
                    "modifiers": "public,static",
                    "implements_list": None,
                    "extends_name": None,
                    "framework_tags": "lombok_builder",
                    "bean_name": None,
                    "signature": f"builder():{class_name}Builder",
                })

            # @Data/@Value/@EqualsAndHashCode: equals/hashCode 方法
            if has_eqhc:
                for m in ("equals", "hashCode"):
                    generated.append({
                        "repo_id": repo_id,
                        "name": m,
                        "kind": "method",
                        "file_path": rel_path,
                        "start_line": parent_sym["start_line"],
                        "end_line": parent_sym["end_line"],
                        "code_snippet": None,
                        "language": "java",
                        "parent_name": class_name,
                        "annotations": "@lombok.Generated",
                        "modifiers": "public",
                        "implements_list": None,
                        "extends_name": None,
                        "framework_tags": "lombok_equals_hashcode",
                        "bean_name": None,
                        "signature": f"{m}(Object):{'boolean' if m == 'equals' else 'int'}",
                    })

            # @Slf4j/@Log/@Log4j2/@CommonsLog: log 字段
            logger_ann = next(
                (a for a in lombok_anns if a in cls._LOGGER_TYPES), None
            )
            if logger_ann:
                generated.append({
                    "repo_id": repo_id,
                    "name": "log",
                    "kind": "field",
                    "file_path": rel_path,
                    "start_line": parent_sym["start_line"],
                    "end_line": parent_sym["end_line"],
                    "code_snippet": None,
                    "language": "java",
                    "parent_name": class_name,
                    "annotations": "@lombok.Generated",
                    "modifiers": "private,static,final",
                    "implements_list": None,
                    "extends_name": None,
                    "framework_tags": "lombok_logger",
                    "bean_name": None,
                    "signature": f"{cls._LOGGER_TYPES[logger_ann]}:log",
                })

            # 全参构造
            if has_all_args and fields:
                param_types = ",".join(
                    (f.get("signature") or "Object").split(":")[0] for f in fields
                )
                generated.append({
                    "repo_id": repo_id,
                    "name": "<init>",
                    "kind": "constructor",
                    "file_path": rel_path,
                    "start_line": parent_sym["start_line"],
                    "end_line": parent_sym["end_line"],
                    "code_snippet": None,
                    "language": "java",
                    "parent_name": class_name,
                    "annotations": "@lombok.Generated",
                    "modifiers": "public",
                    "implements_list": None,
                    "extends_name": None,
                    "framework_tags": "lombok_constructor",
                    "bean_name": None,
                    "signature": f"<init>({param_types})",
                })

        return generated


class JavaDualEngineParser(BaseParser):
    """Java 双引擎解析器: JavaParser + Spoon

    解析流程:
    1. Phase 1 (JavaParser/javalang): 快速语法扫描，提取所有基础符号
    2. Phase 2 (LombokExpander): 展开隐式 Lombok 方法
    3. Phase 3 (Spoon, 可选): 深度语义分析，增量补充类型解析、调用关系

    设计原则:
    - JavaParser 保证速度和鲁棒性，即使代码不完整也能部分解析
    - Spoon 保证深度和精度，需要完整编译环境和 Java 运行时
    - 双引擎结果合并时以 JavaParser 为基础，Spoon 做增量补充
    - Spoon 不可用时优雅降级，不影响基础功能
    """

    language = "java"

    # 内部引擎实例
    _javaparser = JavaParserEngine()

    def parse_file(self, file_path: str, rel_path: str, repo_id: int) -> list[dict]:
        """解析单个 Java 文件

        Phase 1: 使用 JavaParser (javalang) 快速提取符号
        """
        symbols = self._javaparser.parse_file(file_path, rel_path, repo_id)
        return symbols

    def post_parse_expand(self, all_symbols: list[dict]) -> list[dict]:
        """解析后处理: Lombok 展开和 Spoon 深度分析

        在 ParserService 完成所有文件解析后调用
        """
        # Lombok 展开
        lombok_symbols = LombokExpander.expand(all_symbols)
        all_symbols.extend(lombok_symbols)
        return all_symbols

    def run_spoon_analysis(self, all_symbols: list[dict], repo_path: str, source_files: list[str] | None = None) -> dict:
        """Phase 3: 执行 Spoon 深度语义分析

        Args:
            all_symbols: JavaParser 阶段的全部符号
            repo_path: 仓库本地路径

        Returns:
            Spoon 分析结果 dict，用于增量补充调用图等
        """
        spoon = SpoonEngine(repo_path)
        if not spoon.is_available():
            logger.info("Spoon 引擎不可用，跳过深度语义分析")
            return spoon._empty_result("缺少 Java 运行时或分析器 JAR")

        logger.info(f"启动 Spoon 深度分析, 仓库路径={repo_path}")
        result = spoon.analyze(all_symbols, source_files)

        type_count = len(result.get("type_resolutions", {}))
        call_count = len(result.get("call_edges", []))
        di_count = len(result.get("spring_di_edges", []))
        mybatis_count = len(result.get("mybatis_bindings", []))
        branch_count = len(result.get("branch_conditions", []))
        logger.info(
            f"Spoon 分析完成: 类型解析={type_count}, 调用边={call_count}, "
            f"DI边={di_count}, MyBatis绑定={mybatis_count}, 分支条件={branch_count}"
        )
        return result

    def merge_spoon_results(self, all_symbols: list[dict], spoon_result: dict) -> list[dict]:
        """合并 Spoon 深度分析结果到符号列表

        将 Spoon 的类型解析结果回填到符号的 _fqn 字段
        """
        type_resolutions = spoon_result.get("type_resolutions", {})
        if not type_resolutions:
            return all_symbols

        # 回填全限定名
        for sym in all_symbols:
            if sym.get("language") != "java":
                continue
            name = sym.get("name")
            if name in type_resolutions:
                sym["_fqn"] = type_resolutions[name]

        return all_symbols

    def expand_mapper_methods(self, all_symbols: list[dict], spoon_result: dict) -> list[dict]:
        """为 Spoon 检测到的 mybatis 调用边补齐 mapper 方法符号

        MyBatis-Plus BaseMapper 的泛型方法（selectById/insert/updateById 等）
        声明在依赖 jar 中、不在源码里，javalang 阶段不会产出符号。
        不补符号则这些调用边因 callee 无法匹配而被丢弃，链路图到不了持久层。
        """
        call_edges = spoon_result.get("call_edges", [])
        if not any(e.get("call_type") == "mybatis" for e in call_edges):
            return all_symbols

        # MyBatis-Plus mapper 接口: extends_name 含 BaseMapper
        mapper_symbols: dict[str, dict] = {}
        for sym in all_symbols:
            if sym.get("language") == "java" and sym.get("kind") == "interface":
                extends = sym.get("extends_name") or ""
                if "BaseMapper" in extends:
                    mapper_symbols[sym["name"]] = sym
        if not mapper_symbols:
            return all_symbols

        existing = {
            (s.get("parent_name"), s.get("name"))
            for s in all_symbols
            if s.get("kind") in ("method", "abstract_method", "default_method")
        }

        generated = []
        for edge in call_edges:
            if edge.get("call_type") != "mybatis":
                continue
            # callee_fqn 形如 com.xxx.XxMapper.selectById
            callee_fqn = edge.get("callee_fqn") or ""
            if "." not in callee_fqn:
                continue
            mapper_fqn, method = callee_fqn.rsplit(".", 1)
            mapper_name = mapper_fqn.rsplit(".", 1)[-1]
            mapper_sym = mapper_symbols.get(mapper_name)
            if not mapper_sym:
                continue
            if (mapper_name, method) in existing:
                continue
            existing.add((mapper_name, method))
            generated.append({
                "repo_id": mapper_sym["repo_id"],
                "name": method,
                "kind": "method",
                "file_path": mapper_sym["file_path"],
                "start_line": mapper_sym["start_line"],
                "end_line": mapper_sym["end_line"],
                "code_snippet": None,
                "language": "java",
                "parent_name": mapper_name,
                "annotations": None,
                "modifiers": "public",
                "implements_list": None,
                "extends_name": None,
                "framework_tags": "mybatis_plus",
                "bean_name": None,
                "signature": None,
            })

        if generated:
            logger.info(f"补齐 MyBatis-Plus mapper 方法符号: {len(generated)} 个")
            all_symbols.extend(generated)
        return all_symbols

    def attach_branch_conditions(self, all_symbols: list[dict], spoon_result: dict) -> list[dict]:
        """将 Spoon 提取的分支条件（if/case 规则逻辑）回填到所属方法符号

        Spoon 输出 branch_conditions: [{class_name, method_name, file_path, line, kind, condition}]
        按 (file_path, parent_name=class_name, name=method_name) 匹配符号，
        存为 JSON 字符串（Symbol.branch_conditions 列），链路图按节点展示规则逻辑。
        """
        branches = spoon_result.get("branch_conditions", [])
        if not branches:
            return all_symbols

        import json as _json

        index: dict[tuple, list[dict]] = {}
        for b in branches:
            key = (b.get("file_path"), b.get("class_name"), b.get("method_name"))
            index.setdefault(key, []).append({
                "kind": b.get("kind"),
                "condition": b.get("condition"),
                "line": b.get("line"),
            })

        matched = 0
        for sym in all_symbols:
            if sym.get("language") != "java" or sym.get("kind") != "method":
                continue
            key = (sym.get("file_path"), sym.get("parent_name"), sym.get("name"))
            conds = sorted((b for b in index.get(key, []) if sym["start_line"] <= (b["line"] or 0) <= sym["end_line"]),
                           key=lambda b: b["line"])
            if conds:
                sym["branch_conditions"] = _json.dumps(conds, ensure_ascii=False)
                matched += len(conds)

        logger.info(f"分支条件回填完成: {len(branches)} 条 -> {matched} 条挂载到符号")
        return all_symbols
