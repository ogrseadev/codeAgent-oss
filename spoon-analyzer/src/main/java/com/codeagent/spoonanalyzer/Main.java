package com.codeagent.spoonanalyzer;

import com.fasterxml.jackson.databind.ObjectMapper;
import spoon.Launcher;
import spoon.reflect.CtModel;
import spoon.reflect.declaration.CtElement;

import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Spoon 深度语义分析器入口
 *
 * 用法: java -jar spoon-analyzer.jar --source <repo_path> [--symbols <symbols.json>]
 *
 * 结果以单行 JSON 输出到 stdout（契约与后端 SpoonEngine.analyze 一致）:
 *   type_resolutions:  {简单类名: 全限定名}
 *   call_edges:       [{caller_fqn, callee_fqn, call_type, caller_name, caller_parent_name,
 *                        caller_file_path, callee_name, callee_parent_name, label}]
 *   spring_di_edges:  [{caller_fqn, callee_fqn, injection_type}]
 *   mybatis_bindings: [{mapper_fqn, method, sql_type, sql, file_path}]
 *   branch_conditions:[{method_fqn, class_name, method_name, file_path, line, kind, condition}]
 */
public class Main {

    public static void main(String[] args) throws Exception {
        String source = null;
        String symbolsFile = null;
        String sourceFiles = null;
        boolean debug = false;
        for (int i = 0; i < args.length; i++) {
            if ("--source".equals(args[i]) && i + 1 < args.length) {
                source = args[i + 1];
            } else if ("--symbols".equals(args[i]) && i + 1 < args.length) {
                symbolsFile = args[i + 1];
            } else if ("--source-files".equals(args[i]) && i + 1 < args.length) {
                sourceFiles = args[++i];
            } else if ("--debug".equals(args[i])) {
                debug = true;
            }
        }
        if (source == null) {
            System.err.println("用法: spoon-analyzer --source <repo_path> [--symbols <file>]");
            System.exit(2);
        }

        // 读取符号文件（校验契约可用性，内容不参与分析）
        if (symbolsFile != null) {
            try {
                List<?> symbols = new ObjectMapper().readValue(new java.io.File(symbolsFile), List.class);
                System.err.println("已读取符号文件, 条目数=" + symbols.size());
            } catch (Exception e) {
                System.err.println("符号文件读取失败(忽略): " + e.getMessage());
            }
        }

        // 构建 Spoon 模型（no-classpath 模式：目标工程无需可编译）
        Path sourceRoot = Paths.get(source).toRealPath();
        Launcher launcher = new Launcher();
        if (sourceFiles == null) {
            launcher.addInputResource(sourceRoot.toString());
        } else {
            String[] paths = new ObjectMapper().readValue(Paths.get(sourceFiles).toFile(), String[].class);
            for (String path : paths) {
                Path sourceFile = sourceRoot.resolve(path).normalize();
                if (!sourceFile.startsWith(sourceRoot)) throw new IllegalArgumentException("Invalid source path");
                launcher.addInputResource(sourceFile.toString());
            }
        }
        launcher.getEnvironment().setNoClasspath(true);
        launcher.getEnvironment().setComplianceLevel(17);
        launcher.getEnvironment().setCommentEnabled(false);
        launcher.getEnvironment().setAutoImports(false);
        // 关闭 Spoon 自身日志，保证 stdout 只有结果 JSON
        launcher.getEnvironment().setLevel("OFF");
        CtModel model = launcher.buildModel();

        CallGraphAnalyzer analyzer = new CallGraphAnalyzer(model, sourceRoot);
        // MyBatis 绑定 = XML mapper 扫描 + 注解式 SQL 扫描
        List<Map<String, Object>> mybatisBindings = MyBatisScanner.scan(sourceRoot);
        mybatisBindings.addAll(analyzer.collectMyBatisBindings());

        Map<String, Object> result = new LinkedHashMap<>();
        result.put("type_resolutions", analyzer.buildTypeResolutions());
        result.put("call_edges", analyzer.collectCallEdges());
        result.put("spring_di_edges", analyzer.collectSpringDiEdges());
        result.put("mybatis_bindings", mybatisBindings);
        result.put("branch_conditions", analyzer.collectBranchConditions());

        // 输出到 stdout（与 stderr 日志分离）
        ObjectMapper mapper = new ObjectMapper();
        System.out.println(mapper.writeValueAsString(result));
    }
}
