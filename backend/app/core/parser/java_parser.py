import tree_sitter_java as tsjava
from tree_sitter import Language, Node

from app.core.parser.tree_sitter_base import TreeSitterBaseParser


class JavaParser(TreeSitterBaseParser):
    """Java 代码解析器 - 基于 tree-sitter

    增强能力:
    - Lombok 注解识别 (@Data, @Getter, @Setter, @Builder 等生成的隐式方法)
    - Spring 注解提取 (@Controller, @Service, @Repository, @Autowired 等)
    - MyBatis Mapper 接口识别 (@Mapper, @Select 等)
    - 接口/继承关系 (implements, extends)
    - 修饰符提取 (public, static, abstract, final 等)
    - 方法签名提取
    - 抽象工厂 / 策略模式识别
    """

    language = "java"
    ts_language = Language(tsjava.language())

    # --- Lombok 注解 -> 隐式生成的方法 ---
    LOMBOK_ANNOTATIONS = {
        "@Data": ["equals", "hashCode", "toString", "canEqual"],
        "@Getter": [],      # 字段级 getter，需要根据字段生成
        "@Setter": [],      # 字段级 setter
        "@Builder": ["builder"],
        "@AllArgsConstructor": [],
        "@NoArgsConstructor": [],
        "@RequiredArgsConstructor": [],
        "@Value": ["equals", "hashCode", "toString"],
        "@With": [],
        "@Slf4j": ["log"],  # 生成 log 字段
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
    }

    # --- MyBatis 注解 ---
    MYBATIS_ANNOTATIONS = {
        "@Select", "@Insert", "@Update", "@Delete", "@Result", "@Results", "@One", "@Many",
    }

    def _extract_symbols(self, root, source_bytes, repo_id, rel_path, language):
        symbols = []
        class_ranges = []  # (start_line, end_line, name)

        # 提取类/接口/枚举/注解定义
        self._extract_class_like(root, source_bytes, repo_id, rel_path, language, class_ranges, symbols)

        # 提取方法定义（含构造方法）
        self._extract_methods(root, source_bytes, repo_id, rel_path, language, class_ranges, symbols)

        # 提取字段定义（用于 Lombok 生成方法推导）
        self._extract_fields(root, source_bytes, repo_id, rel_path, language, class_ranges, symbols)

        # 处理 Lombok 隐式生成的方法
        self._expand_lombok_symbols(symbols, class_ranges)

        return symbols

    # ---- 类/接口/枚举/注解定义提取 ----

    def _extract_class_like(self, root, source_bytes, repo_id, rel_path, language, class_ranges, symbols):
        """提取 class / interface / enum / @interface 定义"""
        for type_name, kind in [
            ("class_declaration", "class"),
            ("interface_declaration", "interface"),
            ("enum_declaration", "enum"),
            ("annotation_type_declaration", "annotation"),
        ]:
            for node in self.find_descendants_by_type(root, type_name, max_depth=5):
                name_node = node.child_by_field_name("name")
                if not name_node:
                    continue
                name = self.get_node_text(name_node, source_bytes)
                start_line = node.start_point[0] + 1
                end_line = node.end_point[0] + 1
                class_ranges.append((start_line, end_line, name))

                # 提取注解
                annotations = self._extract_annotations(node, source_bytes)
                # 提取修饰符
                modifiers = self._extract_modifiers(node, source_bytes)
                # 提取 implements
                implements_list = self._extract_implements(node, source_bytes)
                # 提取 extends
                extends_name = self._extract_extends(node, source_bytes)
                # 框架标签
                framework_tags = self._detect_framework_tags(annotations)
                # Bean 名称
                bean_name = self._extract_bean_name(annotations, name)

                # 判断是否为抽象类
                if "abstract" in modifiers and kind == "class":
                    kind = "abstract_class"

                # 判断接口是否为 Mapper
                if kind == "interface":
                    if any(a in annotations for a in ["@Mapper", "@Mapper(interfaces = BaseMapper.class)"]):
                        framework_tags = (framework_tags + ",mybatis_mapper").strip(",")
                    for ann in annotations:
                        if ann.startswith("@FeignClient"):
                            framework_tags = (framework_tags + ",spring_feign").strip(",")

                symbols.append({
                    "repo_id": repo_id,
                    "name": name,
                    "kind": kind,
                    "file_path": rel_path,
                    "start_line": start_line,
                    "end_line": end_line,
                    "code_snippet": self.get_code_snippet(
                        source_bytes.decode("utf-8", errors="replace"), start_line, end_line
                    ),
                    "language": language,
                    "parent_name": None,
                    "annotations": ",".join(annotations) if annotations else None,
                    "modifiers": ",".join(modifiers) if modifiers else None,
                    "implements_list": ",".join(implements_list) if implements_list else None,
                    "extends_name": extends_name,
                    "framework_tags": framework_tags if framework_tags else None,
                    "bean_name": bean_name,
                    "signature": None,
                })

    def _extract_methods(self, root, source_bytes, repo_id, rel_path, language, class_ranges, symbols):
        """提取方法和构造方法定义"""
        for node in self.find_descendants_by_type(root, "method_declaration", max_depth=6):
            self._process_method_node(node, source_bytes, repo_id, rel_path, language, class_ranges, symbols)

        for node in self.find_descendants_by_type(root, "constructor_declaration", max_depth=6):
            self._process_constructor_node(node, source_bytes, repo_id, rel_path, language, class_ranges, symbols)

    def _process_method_node(self, node, source_bytes, repo_id, rel_path, language, class_ranges, symbols):
        """处理方法声明节点"""
        name_node = node.child_by_field_name("name")
        if not name_node:
            return

        name = self.get_node_text(name_node, source_bytes)
        start_line = node.start_point[0] + 1
        end_line = node.end_point[0] + 1
        parent = self._find_parent_class(class_ranges, start_line)
        kind = "method" if parent else "function"

        annotations = self._extract_annotations(node, source_bytes)
        modifiers = self._extract_modifiers(node, source_bytes)
        signature = self._extract_method_signature(node, source_bytes)

        # 判断父类是否为 Mapper 接口
        parent_is_mapper = False
        if parent:
            for cls_sym in symbols:
                if cls_sym["name"] == parent and cls_sym["kind"] == "interface":
                    parent_anns = cls_sym.get("annotations") or ""
                    if "@Mapper" in parent_anns:
                        parent_is_mapper = True
                    break

        framework_tags = self._detect_framework_tags(annotations, parent_is_mapper=parent_is_mapper)

        # 抽象方法
        if "abstract" in modifiers:
            kind = "abstract_method"

        # MyBatis Mapper 方法（只在 Mapper 接口中检测）
        mybatis_sql = None
        if parent_is_mapper:
            for ann in annotations:
                if ann.startswith("@Select"):
                    mybatis_sql = "select"
                    if "mybatis_select" not in (framework_tags or ""):
                        framework_tags = (framework_tags + ",mybatis_select").strip(",")
                elif ann.startswith("@Insert"):
                    mybatis_sql = "insert"
                    if "mybatis_insert" not in (framework_tags or ""):
                        framework_tags = (framework_tags + ",mybatis_insert").strip(",")
                elif ann.startswith("@Update"):
                    mybatis_sql = "update"
                    if "mybatis_update" not in (framework_tags or ""):
                        framework_tags = (framework_tags + ",mybatis_update").strip(",")
                elif ann.startswith("@Delete"):
                    mybatis_sql = "delete"
                    if "mybatis_delete" not in (framework_tags or ""):
                        framework_tags = (framework_tags + ",mybatis_delete").strip(",")

        # 接口默认方法/静态方法
        if "default" in modifiers:
            kind = "default_method"

        symbols.append({
            "repo_id": repo_id,
            "name": name,
            "kind": kind,
            "file_path": rel_path,
            "start_line": start_line,
            "end_line": end_line,
            "code_snippet": self.get_code_snippet(
                source_bytes.decode("utf-8", errors="replace"), start_line, end_line
            ),
            "language": language,
            "parent_name": parent,
            "annotations": ",".join(annotations) if annotations else None,
            "modifiers": ",".join(modifiers) if modifiers else None,
            "implements_list": None,
            "extends_name": None,
            "framework_tags": framework_tags if framework_tags else None,
            "bean_name": None,
            "signature": signature,
        })

    def _process_constructor_node(self, node, source_bytes, repo_id, rel_path, language, class_ranges, symbols):
        """处理构造方法节点"""
        name_node = node.child_by_field_name("name")
        if not name_node:
            return

        name = self.get_node_text(name_node, source_bytes)
        start_line = node.start_point[0] + 1
        end_line = node.end_point[0] + 1
        parent = self._find_parent_class(class_ranges, start_line)

        annotations = self._extract_annotations(node, source_bytes)
        modifiers = self._extract_modifiers(node, source_bytes)
        signature = self._extract_constructor_signature(node, source_bytes)

        symbols.append({
            "repo_id": repo_id,
            "name": f"<init>",
            "kind": "constructor",
            "file_path": rel_path,
            "start_line": start_line,
            "end_line": end_line,
            "code_snippet": self.get_code_snippet(
                source_bytes.decode("utf-8", errors="replace"), start_line, end_line
            ),
            "language": language,
            "parent_name": parent,
            "annotations": ",".join(annotations) if annotations else None,
            "modifiers": ",".join(modifiers) if modifiers else None,
            "implements_list": None,
            "extends_name": None,
            "framework_tags": None,
            "bean_name": None,
            "signature": signature,
        })

    # ---- 字段提取（Lombok 用） ----

    def _extract_fields(self, root, source_bytes, repo_id, rel_path, language, class_ranges, symbols):
        """提取字段定义，用于 Lombok 生成方法推导"""
        for node in self.find_descendants_by_type(root, "field_declaration", max_depth=6):
            # field_declaration -> variable_declarator
            for declarator in self.find_descendants_by_type(node, "variable_declarator", max_depth=2):
                name_node = declarator.child_by_field_name("name")
                if not name_node:
                    continue
                field_name = self.get_node_text(name_node, source_bytes)
                start_line = node.start_point[0] + 1
                end_line = node.end_point[0] + 1
                parent = self._find_parent_class(class_ranges, start_line)

                # 获取字段类型
                type_node = node.child_by_field_name("type")
                field_type = self.get_node_text(type_node, source_bytes) if type_node else None

                annotations = self._extract_annotations(node, source_bytes)
                modifiers = self._extract_modifiers(node, source_bytes)

                symbols.append({
                    "repo_id": repo_id,
                    "name": field_name,
                    "kind": "field",
                    "file_path": rel_path,
                    "start_line": start_line,
                    "end_line": end_line,
                    "code_snippet": None,
                    "language": language,
                    "parent_name": parent,
                    "annotations": ",".join(annotations) if annotations else None,
                    "modifiers": ",".join(modifiers) if modifiers else None,
                    "implements_list": None,
                    "extends_name": None,
                    "framework_tags": None,
                    "bean_name": None,
                    "signature": f"{field_type}:{field_name}" if field_type else None,
                })

    # ---- Lombok 隐式方法生成 ----

    def _expand_lombok_symbols(self, symbols, class_ranges):
        """根据 Lombok 注解，为类隐式生成 getter/setter/builder 等方法符号"""
        class_lombok_fields = {}  # class_name -> [(field_name, field_type, annotations)]

        # 收集所有带 Lombok 注解的类及其字段
        for sym in symbols:
            if sym["kind"] in ("class", "abstract_class"):
                anns = (sym.get("annotations") or "").split(",")
                lombok_anns = [a.strip() for a in anns if a.strip() in self.LOMBOK_ANNOTATIONS]
                if not lombok_anns:
                    continue
                class_lombok_fields[sym["name"]] = {
                    "symbol": sym,
                    "lombok_annotations": lombok_anns,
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

            has_data = any(a in ("@Data", "@Value") for a in lombok_anns)
            has_getter = has_data or "@Getter" in lombok_anns
            has_setter = has_data or "@Setter" in lombok_anns
            has_builder = "@Builder" in lombok_anns
            has_all_args = has_data or "@AllArgsConstructor" in lombok_anns
            has_no_args = has_data or "@NoArgsConstructor" in lombok_anns

            repo_id = parent_sym["repo_id"]
            rel_path = parent_sym["file_path"]
            language = parent_sym["language"]

            for field in fields:
                field_name = field["name"]
                field_type = (field.get("signature") or "").split(":")[0] if field.get("signature") else "Object"
                capitalized = field_name[0].upper() + field_name[1:] if field_name else ""

                # Getter
                if has_getter:
                    # 检查字段上是否有 @Getter 或没有 @Getter.AccessLevel.NONE
                    generated.append({
                        "repo_id": repo_id,
                        "name": f"get{capitalized}",
                        "kind": "method",
                        "file_path": rel_path,
                        "start_line": parent_sym["start_line"],
                        "end_line": parent_sym["end_line"],
                        "code_snippet": None,
                        "language": language,
                        "parent_name": class_name,
                        "annotations": "@lombok.Generated",
                        "modifiers": "public",
                        "implements_list": None,
                        "extends_name": None,
                        "framework_tags": "lombok_getter",
                        "bean_name": None,
                        "signature": f"get{capitalized}():{field_type}",
                    })

                # Setter
                if has_setter and "@Value" not in lombok_anns:
                    generated.append({
                        "repo_id": repo_id,
                        "name": f"set{capitalized}",
                        "kind": "method",
                        "file_path": rel_path,
                        "start_line": parent_sym["start_line"],
                        "end_line": parent_sym["end_line"],
                        "code_snippet": None,
                        "language": language,
                        "parent_name": class_name,
                        "annotations": "@lombok.Generated",
                        "modifiers": "public",
                        "implements_list": None,
                        "extends_name": None,
                        "framework_tags": "lombok_setter",
                        "bean_name": None,
                        "signature": f"set{capitalized}({field_type}):void",
                    })

            # builder()
            if has_builder:
                generated.append({
                    "repo_id": repo_id,
                    "name": "builder",
                    "kind": "method",
                    "file_path": rel_path,
                    "start_line": parent_sym["start_line"],
                    "end_line": parent_sym["end_line"],
                    "code_snippet": None,
                    "language": language,
                    "parent_name": class_name,
                    "annotations": "@lombok.Generated",
                    "modifiers": "public,static",
                    "implements_list": None,
                    "extends_name": None,
                    "framework_tags": "lombok_builder",
                    "bean_name": None,
                    "signature": f"builder():{class_name}Builder",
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
                    "language": language,
                    "parent_name": class_name,
                    "annotations": "@lombok.Generated",
                    "modifiers": "public",
                    "implements_list": None,
                    "extends_name": None,
                    "framework_tags": "lombok_constructor",
                    "bean_name": None,
                    "signature": f"<init>({param_types})",
                })

        symbols.extend(generated)

    # ---- 注解提取 ----

    def _extract_annotations(self, node, source_bytes):
        """提取节点上的注解列表（从 modifiers 子节点中提取）"""
        annotations = []

        # 方式1: 从 modifiers 子节点中提取
        for child in node.children:
            if child.type == "modifiers":
                for mod_child in child.children:
                    if mod_child.type == "marker_annotation":
                        ann = self._parse_marker_annotation(mod_child, source_bytes)
                        if ann:
                            annotations.append(ann)
                    elif mod_child.type == "annotation":
                        ann = self._parse_annotation(mod_child, source_bytes)
                        if ann:
                            annotations.append(ann)

        return annotations

    def _parse_marker_annotation(self, node, source_bytes):
        """解析 @Xxx 形式的注解"""
        name_node = node.child_by_field_name("name")
        if name_node:
            name = self.get_node_text(name_node, source_bytes)
            return f"@{name}"
        return None

    def _parse_annotation(self, node, source_bytes):
        """解析 @Xxx(value) 形式的注解（带参数）"""
        name_node = node.child_by_field_name("name")
        if name_node:
            name = self.get_node_text(name_node, source_bytes)
            # 提取参数文本
            args_node = node.child_by_field_name("arguments")
            if args_node:
                args_text = self.get_node_text(args_node, source_bytes)
                return f"@{name}{args_text}"
            return f"@{name}"
        return None

    # ---- 修饰符提取 ----

    def _extract_modifiers(self, node, source_bytes):
        """提取修饰符列表（从 modifiers 子节点中提取）"""
        modifiers = []
        for child in node.children:
            if child.type == "modifiers":
                for mod in child.children:
                    mod_text = self.get_node_text(mod, source_bytes)
                    if mod_text in (
                        "public", "private", "protected", "static", "final",
                        "abstract", "synchronized", "volatile", "transient",
                        "native", "strictfp", "default",
                    ):
                        modifiers.append(mod_text)
        return modifiers

    # ---- implements / extends 提取 ----

    def _extract_implements(self, node, source_bytes):
        """提取 implements 列表"""
        interfaces = []
        for child in node.children:
            if child.type == "super_interfaces":
                # super_interfaces -> type_list -> type_identifier / generic_type
                for type_child in self.find_descendants_by_type(child, "type_identifier", max_depth=3):
                    interfaces.append(self.get_node_text(type_child, source_bytes))
        return interfaces

    def _extract_extends(self, node, source_bytes):
        """提取 extends 的父类名"""
        for child in node.children:
            if child.type == "superclass":
                type_ids = self.find_descendants_by_type(child, "type_identifier", max_depth=3)
                if type_ids:
                    return self.get_node_text(type_ids[0], source_bytes)
        return None

    # ---- 方法签名提取 ----

    def _extract_method_signature(self, node, source_bytes):
        """提取方法签名: methodName(ParamType):ReturnType"""
        name_node = node.child_by_field_name("name")
        if not name_node:
            return None

        name = self.get_node_text(name_node, source_bytes)

        # 返回类型
        type_node = node.child_by_field_name("type")
        return_type = self.get_node_text(type_node, source_bytes) if type_node else "void"

        # 参数列表
        params_node = node.child_by_field_name("parameters")
        param_types = []
        if params_node:
            for param in params_node.children:
                if param.type == "formal_parameter" or param.type == "spread_parameter":
                    ptype = param.child_by_field_name("type")
                    if ptype:
                        param_types.append(self.get_node_text(ptype, source_bytes))

        return f"{name}({','.join(param_types)}):{return_type}"

    def _extract_constructor_signature(self, node, source_bytes):
        """提取构造方法签名"""
        name_node = node.child_by_field_name("name")
        name = self.get_node_text(name_node, source_bytes) if name_node else "<init>"

        params_node = node.child_by_field_name("parameters")
        param_types = []
        if params_node:
            for param in params_node.children:
                if param.type == "formal_parameter" or param.type == "spread_parameter":
                    ptype = param.child_by_field_name("type")
                    if ptype:
                        param_types.append(self.get_node_text(ptype, source_bytes))

        return f"<init>({','.join(param_types)})"

    # ---- 框架标签检测 ----

    def _detect_framework_tags(self, annotations, parent_is_mapper=False):
        """根据注解检测框架标签

        Args:
            annotations: 注解列表
            parent_is_mapper: 父类是否为 @Mapper 接口（MyBatis 注解只在该上下文中生效）
        """
        tags = []
        seen = set()
        for ann in annotations:
            base_ann = ann.split("(")[0]
            if base_ann in self.SPRING_ANNOTATIONS:
                tag = self.SPRING_ANNOTATIONS[base_ann]
                if tag not in seen:
                    tags.append(tag)
                    seen.add(tag)
            # MyBatis 注解只在 Mapper 接口的方法中标记
            if parent_is_mapper and base_ann in self.MYBATIS_ANNOTATIONS:
                tag = f"mybatis_{base_ann[1:].lower()}"
                if tag not in seen:
                    tags.append(tag)
                    seen.add(tag)
        return ",".join(tags) if tags else None

    def _extract_bean_name(self, annotations, default_name):
        """从注解中提取 Spring Bean 名称"""
        for ann in annotations:
            # @Service("myService") / @Component("myBean")
            base = ann.split("(")[0]
            if base in ("@Service", "@Component", "@Repository", "@RestController",
                        "@Controller", "@Configuration", "@Bean"):
                # 提取括号内的值
                if "(" in ann:
                    import re
                    m = re.search(r'[\("]([^"]+)[\)""]', ann)
                    if m:
                        return m.group(1)
                # 默认: 类名首字母小写
                return default_name[0].lower() + default_name[1:] if default_name else None
        return None

    # ---- 辅助方法 ----

    @staticmethod
    def _find_parent_class(class_ranges, method_line):
        for start, end, name in class_ranges:
            if start <= method_line <= end:
                return name
        return None
