package com.codeagent.spoonanalyzer;

import org.w3c.dom.Document;
import org.w3c.dom.Element;
import org.w3c.dom.NodeList;

import javax.xml.parsers.DocumentBuilder;
import javax.xml.parsers.DocumentBuilderFactory;
import java.nio.file.FileVisitResult;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * MyBatis Mapper XML 扫描器
 *
 * 从仓库 XML 文件中解析 mapper namespace 与 select/insert/update/delete 语句，
 * 输出 {mapper_fqn, method, sql_type, sql, file_path} 绑定关系。
 */
public final class MyBatisScanner {

    private MyBatisScanner() {
    }

    public static List<Map<String, Object>> scan(Path root) {
        List<Map<String, Object>> bindings = new ArrayList<>();
        if (!Files.isDirectory(root)) {
            return bindings;
        }
        try {
            DocumentBuilderFactory dbf = DocumentBuilderFactory.newInstance();
            // XXE 防护
            dbf.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
            dbf.setExpandEntityReferences(false);
            final DocumentBuilder builder = dbf.newDocumentBuilder();

            Files.walkFileTree(root, new SimpleFileVisitor<Path>() {
                @Override
                public FileVisitResult preVisitDirectory(Path dir, BasicFileAttributes attrs) {
                    String name = dir.getFileName() == null ? "" : dir.getFileName().toString();
                    return ".git".equals(name) ? FileVisitResult.SKIP_SUBTREE : FileVisitResult.CONTINUE;
                }

                @Override
                public FileVisitResult visitFile(Path file, BasicFileAttributes attrs) {
                    if (file.getFileName() != null && file.getFileName().toString().endsWith(".xml")) {
                        parseMapper(file, builder, bindings, root);
                    }
                    return FileVisitResult.CONTINUE;
                }
            });
        } catch (Exception e) {
            System.err.println("MyBatis 扫描失败: " + e.getMessage());
        }
        return bindings;
    }

    private static void parseMapper(Path file, DocumentBuilder builder,
                                   List<Map<String, Object>> out, Path root) {
        try {
            Document doc = builder.parse(file.toFile());
            Element rootEl = doc.getDocumentElement();
            if (!"mapper".equals(rootEl.getTagName())) {
                return;
            }
            String ns = rootEl.getAttribute("namespace");
            if (ns == null || ns.isEmpty()) {
                return;
            }
            String relPath = null;
            try {
                if (file.toAbsolutePath().normalize().startsWith(root)) {
                    relPath = root.relativize(file.toAbsolutePath().normalize())
                            .toString().replace('/', '/');
                }
            } catch (Exception ignored) {
            }
            NodeList children = rootEl.getChildNodes();
            for (int i = 0; i < children.getLength(); i++) {
                if (!(children.item(i) instanceof Element)) {
                    continue;
                }
                Element el = (Element) children.item(i);
                String tag = el.getTagName();
                if (!"select".equals(tag) && !"insert".equals(tag)
                        && !"update".equals(tag) && !"delete".equals(tag)) {
                    continue;
                }
                String id = el.getAttribute("id");
                if (id == null || id.isEmpty()) {
                    continue;
                }
                Map<String, Object> b = new LinkedHashMap<>();
                b.put("mapper_fqn", ns);
                b.put("method", id);
                b.put("sql_type", tag);
                b.put("sql", truncate(el.getTextContent(), 200));
                b.put("file_path", relPath);
                out.add(b);
            }
        } catch (Exception ignored) {
            // 非 Mapper XML 或解析失败：跳过
        }
    }

    private static String truncate(String s, int max) {
        if (s == null) {
            return null;
        }
        String t = s.replaceAll("\\s+", " ").trim();
        return t.length() <= max ? t : t.substring(0, max);
    }
}
