package com.codeagent.spoonanalyzer;

import spoon.reflect.code.CtCatch;
import spoon.reflect.code.CtLambda;
import spoon.reflect.code.CtLiteral;
import spoon.reflect.code.CtNewArray;
import spoon.reflect.code.CtBlock;
import spoon.reflect.code.CtThrow;
import spoon.reflect.code.CtReturn;
import spoon.reflect.declaration.CtElement;
import spoon.reflect.code.CtCase;
import spoon.reflect.code.CtConstructorCall;
import spoon.reflect.code.CtExpression;
import spoon.reflect.code.CtIf;
import spoon.reflect.code.CtInvocation;
import spoon.reflect.code.CtStatement;
import spoon.reflect.code.CtSuperAccess;
import spoon.reflect.code.CtSwitch;
import spoon.reflect.declaration.CtAnnotation;
import spoon.reflect.declaration.CtConstructor;
import spoon.reflect.declaration.CtExecutable;
import spoon.reflect.declaration.CtField;
import spoon.reflect.declaration.CtMethod;
import spoon.reflect.declaration.CtType;
import spoon.reflect.declaration.CtTypeMember;
import spoon.reflect.CtModel;
import spoon.reflect.reference.CtExecutableReference;
import spoon.reflect.reference.CtTypeReference;
import spoon.reflect.visitor.filter.TypeFilter;

import java.io.File;
import java.nio.file.Path;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Deque;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;

/**
 * Spoon 模型分析器
 *
 * 输出四类深度语义信息：
 * 1. 精确调用图（多态分发到所有实现、super/static/constructor 归类、Lombok 访问器折叠为 accessor）
 * 2. Spring/Dubbo 字段注入边（接口注入追加全部实现类）
 * 3. 分支条件（if/switch case 的条件源码，用于"规则逻辑"节点）
 */
public class CallGraphAnalyzer {

    /** Spring / Dubbo 注入注解（按简单名匹配，兼容不同包名版本） */
    private static final Set<String> DI_ANNOTATIONS = new HashSet<>(Arrays.asList(
            "Autowired", "Resource", "Inject", "DubboReference", "Reference"));

    /** Lombok 类级注解：所有字段隐式生成 getter/setter */
    private static final Set<String> LOMBOK_CLASS_ANNOTATIONS = new HashSet<>(Arrays.asList(
            "Data", "Getter", "Setter", "Value"));

    /** MyBatis 注解式 SQL 注解（简单名） */
    private static final Set<String> SQL_ANNOTATIONS = new HashSet<>(Arrays.asList(
            "Select", "Insert", "Update", "Delete"));

    private final CtModel model;
    private final Path sourceRoot;

    /** FQN -> 类型声明（含嵌套类型） */
    private final Map<String, CtType<?>> typeIndex = new LinkedHashMap<>();
    /** 父类型 FQN -> 直接子类型 FQN 集合 */
    private final Map<String, Set<String>> directSubtypes = new HashMap<>();
    /** 类 FQN -> Lombok 隐式访问器方法名集合 */
    private final Map<String, Set<String>> lombokAccessors = new HashMap<>();

    private final List<Map<String, Object>> callEdges = new ArrayList<>();
    private final Set<String> seenEdgeKeys = new HashSet<>();

    public CallGraphAnalyzer(CtModel model, Path sourceRoot) {
        this.model = model;
        this.sourceRoot = sourceRoot;
        buildIndexes();
    }

    // ==================== 索引构建 ====================

    private void buildIndexes() {
        List<CtType<?>> allTypes = model.getRootPackage()
                .filterChildren(new TypeFilter<>(CtType.class)).list();
        for (CtType<?> type : allTypes) {
            typeIndex.put(type.getQualifiedName(), type);
        }
        for (CtType<?> type : allTypes) {
            String subFqn = type.getQualifiedName();
            CtTypeReference<?> sup = type.getSuperclass();
            if (sup != null) {
                addDirectSubtype(sup.getQualifiedName(), subFqn);
            }
            for (CtTypeReference<?> itf : type.getSuperInterfaces()) {
                addDirectSubtype(itf.getQualifiedName(), subFqn);
            }
            indexLombok(type);
        }
    }

    private void addDirectSubtype(String parentFqn, String subFqn) {
        if (parentFqn != null && typeIndex.containsKey(parentFqn)) {
            directSubtypes.computeIfAbsent(parentFqn, k -> new LinkedHashSet<>()).add(subFqn);
        }
    }

    /** 收集 Lombok 注解隐式生成的访问器方法名（Spoon 模型中不存在，需单独回退匹配） */
    private void indexLombok(CtType<?> type) {
        Set<String> names = new HashSet<>();
        boolean classLevel = hasAnyAnnotation(type, LOMBOK_CLASS_ANNOTATIONS);
        for (CtTypeMember member : type.getTypeMembers()) {
            if (!(member instanceof CtField)) {
                continue;
            }
            CtField<?> field = (CtField<?>) member;
            String fname = field.getSimpleName();
            if (fname == null || fname.isEmpty()) {
                continue;
            }
            boolean fieldGetter = hasAnyAnnotation(field, "Getter");
            boolean fieldSetter = hasAnyAnnotation(field, "Setter");
            if (classLevel || fieldGetter) {
                names.add(getterName(fname, field.getType()));
            }
            if (classLevel || fieldSetter) {
                names.add("set" + capitalize(fname));
            }
        }
        if (!names.isEmpty()) {
            lombokAccessors.put(type.getQualifiedName(), names);
        }
    }

    private static String getterName(String fieldName, CtTypeReference<?> fieldType) {
        String cap = capitalize(fieldName);
        return "boolean".equals(fieldType == null ? null : fieldType.toString())
                ? "is" + cap : "get" + cap;
    }

    private static String capitalize(String s) {
        if (s == null || s.isEmpty()) {
            return s;
        }
        return Character.toUpperCase(s.charAt(0)) + s.substring(1);
    }

    private static boolean hasAnyAnnotation(CtTypeMember member, Set<String> names) {
        for (String n : names) {
            if (hasAnyAnnotation(member, n)) {
                return true;
            }
        }
        return false;
    }

    private static boolean hasAnyAnnotation(CtTypeMember member, String simpleName) {
        for (CtAnnotation<?> ann : member.getAnnotations()) {
            CtTypeReference<?> t = ann.getAnnotationType();
            if (t != null && simpleName.equals(t.getSimpleName())) {
                return true;
            }
        }
        return false;
    }

    /** 传递闭包：某类型的所有（含间接）子类型 FQN */
    private Set<String> allSubtypesOf(String fqn) {
        Set<String> result = new LinkedHashSet<>();
        Deque<String> queue = new ArrayDeque<>(directSubtypes.getOrDefault(fqn, new HashSet<>()));
        while (!queue.isEmpty()) {
            String s = queue.poll();
            if (result.add(s)) {
                queue.addAll(directSubtypes.getOrDefault(s, new HashSet<>()));
            }
        }
        return result;
    }

    // ==================== 类型解析 ====================

    public Map<String, String> buildTypeResolutions() {
        Map<String, String> result = new LinkedHashMap<>();
        for (CtType<?> type : typeIndex.values()) {
            result.putIfAbsent(type.getSimpleName(), type.getQualifiedName());
        }
        return result;
    }

    // ==================== 调用图 ====================

    public List<Map<String, Object>> collectCallEdges() {
        for (CtType<?> type : typeIndex.values()) {
            for (CtTypeMember member : type.getTypeMembers()) {
                if (member instanceof CtMethod) {
                    scanExecutable(type, (CtExecutable<?>) member);
                } else if (member instanceof CtConstructor) {
                    scanExecutable(type, (CtExecutable<?>) member);
                }
            }
        }
        return callEdges;
    }

    private void scanExecutable(CtType<?> enclosingType, CtExecutable<?> exec) {
        if (exec.getBody() == null) {
            return;
        }
        List<CtInvocation<?>> invocations = exec.getBody()
                .filterChildren(new TypeFilter<>(CtInvocation.class)).list();
        for (CtInvocation<?> inv : invocations) {
            handleInvocation(enclosingType, exec, inv);
        }
        List<CtConstructorCall<?>> ctorCalls = exec.getBody()
                .filterChildren(new TypeFilter<>(CtConstructorCall.class)).list();
        for (CtConstructorCall<?> call : ctorCalls) {
            handleConstructorCall(enclosingType, exec, call);
        }
    }

    private void handleInvocation(CtType<?> enclosingType, CtExecutable<?> caller, CtInvocation<?> inv) {
        CtExecutableReference<?> ref = inv.getExecutable();
        if (ref == null) {
            return;
        }
        String methodName = ref.getSimpleName();
        if (methodName == null) {
            return;
        }
        CtTypeReference<?> declRef = ref.getDeclaringType();
        CtType<?> declType = declRef == null ? null : typeIndex.get(declRef.getQualifiedName());
        if (declType == null) {
            // 声明类型不可用（no-classpath 下方法声明在依赖中或 Lombok 隐式生成，
            // declRef 可能为 null），回退到接收者静态类型解析：
            // - MyBatis-Plus BaseMapper 泛型方法（selectById/insert 等）
            // - Lombok getter/setter（实体字段在源码中）
            handleExternalDeclaration(enclosingType, caller, inv, methodName, declRef, ref);
            return;
        }

        boolean isSuperCall = inv.getTarget() instanceof CtSuperAccess;
        boolean isStatic = ref.isStatic();
        boolean accessor = isAccessorName(methodName, ref);

        if (isSuperCall || isStatic) {
            String callType = isSuperCall ? "super" : "static";
            CtMethod<?> target = findMethodAlongHierarchy(declType, ref);
            if (target != null) {
                emitEdge(enclosingType, caller, inv, target, callType, isSuperCall ? "super" : null);
            }
            return;
        }

        // 多态分发：解析到声明类型自身及全部子类型的具体实现
        List<CtMethod<?>> targets = findDispatchTargets(declType, ref);
        if (targets.isEmpty() && isLombokAccessor(declType, methodName)) {
            // Lombok 隐式访问器：模型中无声明，按访问器边输出
            emitEdge(enclosingType, caller, inv, 0, declType, methodName, "accessor", null);
            return;
        }
        if (targets.isEmpty() && isMyBatisPlusMapper(declType)) {
            // MyBatis-Plus mapper 接口：方法声明在依赖 BaseMapper 中（如 selectById/insert），
            // 源码模型不可见，直接指向 mapper 接口产出边
            emitEdge(enclosingType, caller, inv, 0, declType, methodName, "mybatis", null);
            return;
        }
        String callType = accessor ? "accessor" : "virtual";
        for (CtMethod<?> target : targets) {
            emitEdge(enclosingType, caller, inv, target, callType, null);
        }
    }

    /**
     * 多态分发目标解析：
     * - 有子类型实现：边只指向实现类中的具体声明（含继承自父类的声明），不指向接口抽象声明
     * - 声明类型是类：自身声明同样是运行时候选
     * - 无任何实现：回落到声明类型自身（含抽象方法）
     */
    private List<CtMethod<?>> findDispatchTargets(CtType<?> declType, CtExecutableReference<?> ref) {
        List<CtMethod<?>> result = new ArrayList<>();
        Set<CtMethod<?>> unique = new LinkedHashSet<>();
        boolean anyImpl = false;
        for (String subFqn : allSubtypesOf(declType.getQualifiedName())) {
            CtType<?> sub = typeIndex.get(subFqn);
            if (sub == null) {
                continue;
            }
            CtMethod<?> m = findMethodAlongHierarchy(sub, ref);
            if (m != null && unique.add(m)) {
                result.add(m);
                anyImpl = true;
            }
        }
        if (!anyImpl) {
            CtMethod<?> own = findMethodAlongHierarchy(declType, ref);
            if (own != null) {
                result.add(own);
            }
        } else if (!declType.isInterface()) {
            // 类声明类型：基类自身实现也是运行时候选
            CtMethod<?> own = findMethodAlongHierarchy(declType, ref);
            if (own != null && unique.add(own)) {
                result.add(own);
            }
        }
        return result;
    }

    private void handleConstructorCall(CtType<?> enclosingType, CtExecutable<?> caller, CtConstructorCall<?> call) {
        CtTypeReference<?> typeRef = call.getType();
        if (typeRef == null) {
            return;
        }
        CtType<?> type = typeIndex.get(typeRef.getQualifiedName());
        if (type == null) {
            return;
        }
        // 构造器符号名与 javalang 阶段一致: name="<init>", parent_name=类名
        emitEdge(enclosingType, caller, call, 0, type, "<init>", "constructor", "new");
    }

    /**
     * 声明类型不可用（依赖库方法 / Lombok 隐式方法 / declRef 为 null）时的
     * 接收者类型回退解析。
     *
     * 解析调用目标的静态类型，若该类型在源码模型中：
     * - MyBatis-Plus mapper（extends BaseMapper）→ "mybatis" 边，保证链路图可达 mapper 节点
     * - Lombok 隐式 getter/setter（方法名匹配访问器形态）→ "accessor" 边
     * - 其余源码类型 → "virtual" 边
     */
    private void handleExternalDeclaration(CtType<?> enclosingType, CtExecutable<?> caller,
                                           CtInvocation<?> inv, String methodName,
                                           CtTypeReference<?> declRef, CtExecutableReference<?> ref) {
        CtExpression<?> target = inv.getTarget();
        if (target == null) {
            return;
        }
        CtTypeReference<?> targetTypeRef;
        try {
            targetTypeRef = target.getType();
        } catch (Exception e) {
            return;
        }
        if (targetTypeRef == null) {
            return;
        }
        CtType<?> receiverType = typeIndex.get(targetTypeRef.getQualifiedName());
        if (receiverType == null) {
            // 接收者类型也不在源码中（JDK/第三方库）：不产出边
            return;
        }
        if (declRef != null
                && receiverType.getQualifiedName().equals(declRef.getQualifiedName())) {
            return;
        }
        if (isMyBatisPlusMapper(receiverType)) {
            emitEdge(enclosingType, caller, inv, 0, receiverType, methodName, "mybatis", null);
            return;
        }
        String callType = isAccessorName(methodName, ref) ? "accessor" : "virtual";
        emitEdge(enclosingType, caller, inv, 0, receiverType, methodName, callType, null);
    }

    /** 是否为 MyBatis-Plus mapper 接口（extends BaseMapper） */
    private boolean isMyBatisPlusMapper(CtType<?> type) {
        if (!type.isInterface()) {
            return false;
        }
        for (CtTypeReference<?> itf : type.getSuperInterfaces()) {
            String fqn = itf.getQualifiedName();
            if (fqn != null && (fqn.startsWith("com.baomidou.") || "BaseMapper".equals(itf.getSimpleName()))) {
                return true;
            }
        }
        return false;
    }

    /** 在类型及其父类/接口链上查找方法声明（精确参数匹配优先，名称+参数个数回退） */
    private CtMethod<?> findMethodAlongHierarchy(CtType<?> start, CtExecutableReference<?> ref) {
        Set<String> visited = new HashSet<>();
        Deque<CtType<?>> queue = new ArrayDeque<>();
        queue.add(start);
        while (!queue.isEmpty()) {
            CtType<?> t = queue.poll();
            if (t == null || !visited.add(t.getQualifiedName())) {
                continue;
            }
            CtMethod<?> m = findMethod(t, ref);
            if (m != null) {
                return m;
            }
            if (t.getSuperclass() != null) {
                CtType<?> sup = typeIndex.get(t.getSuperclass().getQualifiedName());
                if (sup != null) {
                    queue.add(sup);
                }
            }
            for (CtTypeReference<?> itf : t.getSuperInterfaces()) {
                CtType<?> i = typeIndex.get(itf.getQualifiedName());
                if (i != null) {
                    queue.add(i);
                }
            }
        }
        return null;
    }

    private CtMethod<?> findMethod(CtType<?> type, CtExecutableReference<?> ref) {
        String name = ref.getSimpleName();
        List<CtTypeReference<?>> params = ref.getParameters();
        CtMethod<?> fallback = null;
        int matchingArity = 0;
        for (CtTypeMember member : type.getTypeMembers()) {
            if (!(member instanceof CtMethod)) {
                continue;
            }
            CtMethod<?> m = (CtMethod<?>) member;
            if (!m.getSimpleName().equals(name)) {
                continue;
            }
            if (params != null && params.size() != m.getParameters().size()) {
                continue;
            }
            if (params != null && paramsMatch(m, params)) {
                return m;
            }
            matchingArity++;
            fallback = m;
        }
        return matchingArity == 1 ? fallback : null;
    }

    private boolean paramsMatch(CtMethod<?> m, List<CtTypeReference<?>> params) {
        for (int i = 0; i < params.size(); i++) {
            CtTypeReference<?> expected = m.getParameters().get(i).getType();
            CtTypeReference<?> actual = params.get(i);
            if (expected == null || actual == null) {
                return false;
            }
            if (!Objects.equals(expected.getQualifiedName(), actual.getQualifiedName())) {
                return false;
            }
        }
        return true;
    }

    private boolean isAccessorName(String methodName, CtExecutableReference<?> ref) {
        int paramCount = ref.getParameters() == null ? 0 : ref.getParameters().size();
        if (paramCount > 1) {
            return false;
        }
        if ((methodName.startsWith("get") || methodName.startsWith("is")) && methodName.length() > 3
                && Character.isUpperCase(methodName.charAt(3)) && paramCount == 0) {
            return true;
        }
        return methodName.startsWith("set") && methodName.length() > 3
                && Character.isUpperCase(methodName.charAt(3)) && paramCount == 1;
    }

    private boolean isLombokAccessor(CtType<?> declType, String methodName) {
        Set<String> names = lombokAccessors.get(declType.getQualifiedName());
        return names != null && names.contains(methodName);
    }

    private void emitEdge(CtType<?> enclosingType, CtExecutable<?> caller, CtStatement site, CtMethod<?> target,
                          String callType, String label) {
        CtType<?> targetType = target.getDeclaringType();
        emitEdge(enclosingType, caller, site, lineOf(target), targetType, target.getSimpleName(), callType, label);
    }

    private void emitEdge(CtType<?> enclosingType, CtExecutable<?> caller, CtStatement site, int targetLine, CtType<?> targetType,
                          String targetMethodName, String callType, String label) {
        String callerFqn = enclosingType.getQualifiedName() + "." + caller.getSimpleName();
        String calleeFqn = targetType.getQualifiedName() + "." + targetMethodName;
        String key = callerFqn + "|" + lineOf(caller) + "|" + site.getPosition() + "|" + calleeFqn + "|" + targetLine + "|" + callType;
        if (!seenEdgeKeys.add(key)) {
            return;
        }
        Map<String, Object> edge = new LinkedHashMap<>();
        edge.put("caller_fqn", callerFqn);
        edge.put("callee_fqn", calleeFqn);
        edge.put("caller_line", lineOf(caller));
        edge.put("callee_line", targetLine);
        edge.put("callee_file_path", relPathOf(targetType));
        edge.put("call_site_line", lineOf(site));
        Deque<String> guards = new ArrayDeque<>();
        for (CtElement child = site; child != caller && child.isParentInitialized(); child = child.getParent()) {
            CtElement parent = child.getParent();
            if (parent instanceof CtBlock<?> block) {
                // Only unconditional returns/throws prove the opposite branch reaches this statement.
                for (CtStatement previous : block.getStatements()) {
                    if (previous == child) break;
                    if (previous instanceof CtIf test) {
                        boolean exitsThen = terminates(test.getThenStatement());
                        boolean exitsElse = terminates(test.getElseStatement());
                        if (exitsThen != exitsElse) {
                            String condition = sourceText(test.getCondition());
                            guards.addFirst(exitsThen ? "if !(" + condition + ")" : "if " + condition);
                        }
                    }
                }
            } else if (parent instanceof CtIf test) {
                if (child == test.getThenStatement()) guards.addFirst("if " + sourceText(test.getCondition()));
                if (child == test.getElseStatement()) guards.addFirst("else !(" + sourceText(test.getCondition()) + ")");
            } else if (child instanceof CtLambda && parent instanceof CtInvocation<?> submit
                    && "异步提交".equals(futureOperation(submit))) {
                guards.addFirst("异步任务 L" + lineOf(submit));
            } else if (parent instanceof CtCase<?> arm) {
                String cases = arm.getCaseExpressions().stream().map(CallGraphAnalyzer::sourceText)
                        .collect(java.util.stream.Collectors.joining(", "));
                guards.addFirst(cases.isEmpty() ? "default 分支块" : "case " + cases);
            } else if (parent instanceof CtCatch handler) {
                guards.addFirst("catch " + catchParameter(handler));
            }
        }
        if (!guards.isEmpty()) edge.put("condition", truncate(String.join(" › ", guards), 500));
        edge.put("caller_name", caller.getSimpleName());
        edge.put("caller_parent_name", enclosingType.getSimpleName());
        edge.put("caller_file_path", relPathOf(enclosingType));
        edge.put("callee_name", targetMethodName);
        edge.put("callee_parent_name", targetType.getSimpleName());
        edge.put("call_type", callType);
        edge.put("label", label);
        callEdges.add(edge);
    }

    // ==================== Spring / Dubbo DI ====================

    public List<Map<String, Object>> collectSpringDiEdges() {
        List<Map<String, Object>> result = new ArrayList<>();
        for (CtType<?> type : typeIndex.values()) {
            for (CtTypeMember member : type.getTypeMembers()) {
                if (!(member instanceof CtField)) {
                    continue;
                }
                String ann = findDiAnnotation((CtField<?>) member);
                if (ann == null) {
                    continue;
                }
                CtTypeReference<?> fieldType = ((CtField<?>) member).getType();
                if (fieldType == null) {
                    continue;
                }
                String fieldFqn = fieldType.getQualifiedName();
                CtType<?> fieldTypeDef = typeIndex.get(fieldFqn);
                if (fieldTypeDef == null) {
                    continue;
                }
                String callerFqn = type.getQualifiedName();
                result.add(diEdge(callerFqn, fieldFqn, ann));
                // 接口注入：追加到每个实现类的边（多实现下钻）
                if (fieldTypeDef.isInterface()) {
                    for (String subFqn : allSubtypesOf(fieldFqn)) {
                        result.add(diEdge(callerFqn, subFqn, ann + "+impl"));
                    }
                }
            }
        }
        return result;
    }

    private String findDiAnnotation(CtField<?> field) {
        for (CtAnnotation<?> ann : field.getAnnotations()) {
            CtTypeReference<?> t = ann.getAnnotationType();
            if (t != null && DI_ANNOTATIONS.contains(t.getSimpleName())) {
                return t.getSimpleName();
            }
        }
        return null;
    }

    private Map<String, Object> diEdge(String callerFqn, String calleeFqn, String injectionType) {
        Map<String, Object> edge = new LinkedHashMap<>();
        edge.put("caller_fqn", callerFqn);
        edge.put("callee_fqn", calleeFqn);
        edge.put("injection_type", injectionType);
        edge.put("label", injectionType);
        return edge;
    }

    // ==================== MyBatis 注解式 SQL 绑定 ====================

    /**
     * 扫描接口方法上的 @Select/@Insert/@Update/@Delete 注解，
     * 输出与 XML 扫描一致的绑定结构 {mapper_fqn, method, sql_type, sql, file_path}。
     */
    public List<Map<String, Object>> collectMyBatisBindings() {
        List<Map<String, Object>> result = new ArrayList<>();
        for (CtType<?> type : typeIndex.values()) {
            if (!type.isInterface()) {
                continue;
            }
            for (CtTypeMember member : type.getTypeMembers()) {
                if (!(member instanceof CtMethod)) {
                    continue;
                }
                CtMethod<?> method = (CtMethod<?>) member;
                for (CtAnnotation<?> ann : method.getAnnotations()) {
                    CtTypeReference<?> annType = ann.getAnnotationType();
                    String simpleName = annType == null ? null : annType.getSimpleName();
                    if (simpleName == null || !SQL_ANNOTATIONS.contains(simpleName)) {
                        continue;
                    }
                    Map<String, Object> b = new LinkedHashMap<>();
                    b.put("mapper_fqn", type.getQualifiedName());
                    b.put("method", method.getSimpleName());
                    b.put("sql_type", simpleName.toLowerCase());
                    b.put("sql", truncate(annotationSqlText(ann), 200));
                    b.put("file_path", relPathOf(type));
                    b.put("source", "annotation");
                    result.add(b);
                    break;
                }
            }
        }
        return result;
    }

    /** 提取注解中的 SQL 文本（字符串字面量或字符串数组） */
    private static String annotationSqlText(CtAnnotation<?> ann) {
        try {
            Object value = ann.getValue("value");
            if (value == null) {
                return null;
            }
            String text = value.toString();
            // CtLiteral.toString 会带引号，去除首尾引号并压缩空白
            text = text.replaceAll("^\"|\"$", "").replaceAll("\\s+", " ").trim();
            return text.isEmpty() ? null : text;
        } catch (Exception e) {
            return null;
        }
    }

    // ==================== 分支条件（规则逻辑） ====================

    public List<Map<String, Object>> collectBranchConditions() {
        List<Map<String, Object>> result = new ArrayList<>();
        for (CtType<?> type : typeIndex.values()) {
            for (CtTypeMember member : type.getTypeMembers()) {
                if (member instanceof CtMethod) {
                    collectBranches(type, (CtMethod<?>) member, result);
                }
            }
        }
        return result;
    }

    private void collectBranches(CtType<?> type, CtMethod<?> method, List<Map<String, Object>> out) {
        if (method.getBody() == null) {
            return;
        }
        for (CtAnnotation<?> annotation : method.getAnnotations()) {
            String name = annotation.getAnnotationType().getQualifiedName();
            if (!name.equals("org.springframework.kafka.annotation.KafkaListener")) continue;
            CtExpression<?> topics = annotation.getValues().get("topics");
            List<? extends CtExpression<?>> values = topics instanceof CtNewArray<?> array
                    ? array.getElements() : topics == null ? List.of() : List.of(topics);
            for (CtExpression<?> topic : values) addKafkaTopic(type, method, out, topic, "receive", method);
        }
        List<CtIf> ifs = method.getBody().filterChildren(new TypeFilter<>(CtIf.class)).list();
        for (CtIf ifStmt : ifs) {
            if (ifStmt.getParent(CtMethod.class) != method) continue;
            out.add(branch(type, method, "if", sourceText(ifStmt.getCondition()), lineOf(ifStmt)));
        }
        for (CtCatch handler : method.getBody().getElements(new TypeFilter<>(CtCatch.class))) {
            if (handler.getParent(CtMethod.class) != method) continue;
            out.add(branch(type, method, "catch", catchParameter(handler), lineOf(handler)));
        }
        for (CtInvocation<?> invocation : method.getBody().getElements(new TypeFilter<>(CtInvocation.class))) {
            if (invocation.getParent(CtMethod.class) != method) continue;
            CtExecutableReference<?> executable = invocation.getExecutable();
            CtTypeReference<?> receiver = invocation.getTarget() == null ? null : invocation.getTarget().getType();
            if (receiver != null && receiver.getQualifiedName().equals("org.springframework.kafka.core.KafkaTemplate")
                    && executable.getSimpleName().equals("send") && !invocation.getArguments().isEmpty()) {
                addKafkaTopic(type, method, out, invocation.getArguments().get(0), "send", invocation);
            }
            String kind = futureOperation(invocation);
            if (kind != null) out.add(branch(type, method, kind, sourceText(invocation), lineOf(invocation)));
        }
        for (CtReturn<?> exit : method.getBody().getElements(new TypeFilter<>(CtReturn.class))) {
            if (exit.getParent(CtExecutable.class) == method)
                out.add(branch(type, method, "返回", sourceText(exit), lineOf(exit)));
        }
        List<CtSwitch<?>> switches = method.getBody().filterChildren(new TypeFilter<>(CtSwitch.class)).list();
        for (CtSwitch<?> sw : switches) {
            if (sw.getParent(CtMethod.class) != method) continue;
            String selector = sourceText(sw.getSelector());
            for (CtCase<?> c : sw.getCases()) {
                for (CtExpression<?> caseExpr : c.getCaseExpressions()) {
                    out.add(branch(type, method, "case",
                            selector + " == " + sourceText(caseExpr), lineOf(c)));
                }
            }
        }
    }

    private void addKafkaTopic(CtType<?> type, CtMethod<?> method, List<Map<String, Object>> out,
                              CtExpression<?> topic, String direction, CtElement source) {
        if (topic instanceof CtLiteral<?> literal && literal.getValue() instanceof String name
                && name.matches("[a-zA-Z0-9._-]{1,249}")) {
            out.add(branch(type, method, "kafka." + direction, name, lineOf(source)));
        }
    }

    private static boolean terminates(CtStatement stmt) {
        if (stmt instanceof CtBlock<?> block && !block.getStatements().isEmpty()) return terminates(block.getLastStatement());
        return stmt instanceof CtReturn || stmt instanceof CtThrow;
    }

    private static String futureOperation(CtInvocation<?> invocation) {
        CtExecutableReference<?> ref = invocation.getExecutable();
        if (ref == null || ref.getDeclaringType() == null
                || !"java.util.concurrent.CompletableFuture".equals(ref.getDeclaringType().getQualifiedName())) return null;
        return switch (ref.getSimpleName()) {
            case "supplyAsync", "runAsync", "thenAcceptAsync", "thenApplyAsync", "thenComposeAsync",
                 "thenRunAsync", "whenCompleteAsync", "handleAsync" -> "异步提交";
            case "allOf" -> "全部完成条件";
            case "anyOf" -> "任一完成条件";
            case "join", "get" -> "等待结果";
            default -> null;
        };
    }

    private Map<String, Object> branch(CtType<?> type, CtMethod<?> method, String kind,
                                       String condition, int line) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("method_fqn", type.getQualifiedName() + "." + method.getSimpleName());
        m.put("class_name", type.getSimpleName());
        m.put("method_name", method.getSimpleName());
        m.put("file_path", relPathOf(type));
        m.put("line", line);
        m.put("kind", kind);
        m.put("condition", truncate(condition, 160));
        return m;
    }

    private static String catchParameter(CtCatch handler) {
        try {
            return handler.getParameter().toString();
        } catch (RuntimeException unresolved) {
            return sourceText(handler.getParameter());
        }
    }

    private static String sourceText(CtElement element) {
        if (element == null) return "";
        try {
            var position = element.getPosition();
            if (position.isValidPosition()) {
                String source = position.getCompilationUnit().getOriginalSourceCode();
                if (source != null) return source.substring(position.getSourceStart(), position.getSourceEnd() + 1);
            }
            return element.toString();
        } catch (Exception e) {
            return "";
        }
    }

    private static int lineOf(CtElement stmt) {
        try {
            if (stmt.getPosition() != null && stmt.getPosition().getLine() > 0) {
                return stmt.getPosition().getLine();
            }
        } catch (Exception ignored) {
        }
        return 0;
    }

    private static String truncate(String s, int max) {
        if (s == null) {
            return null;
        }
        String t = s.replaceAll("\\s+", " ").trim();
        return t.length() <= max ? t : t.substring(0, max);
    }

    private String relPathOf(CtType<?> type) {
        try {
            File f = type.getPosition().getFile();
            if (f == null) {
                return null;
            }
            Path p = f.toPath().toAbsolutePath().normalize();
            if (p.startsWith(sourceRoot)) {
                return sourceRoot.relativize(p).toString().replace(File.separatorChar, '/');
            }
            return p.toString();
        } catch (Exception e) {
            return null;
        }
    }
}
