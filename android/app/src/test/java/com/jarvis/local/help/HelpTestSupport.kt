package com.jarvis.local.help

import java.io.File
import org.json.JSONArray
import org.json.JSONObject

/** Gradle runs unit tests with android/app as the working directory; the KB is the repository's help/kb. */
internal object HelpTestSupport {
    fun repo(path: String): File = listOf(File("../../$path"), File(path), File("../$path")).first { it.exists() }
    fun kbDir(): File = repo("help/kb")
    fun kbFiles(): List<String> = kbDir().listFiles { f -> f.name.endsWith(".json") && f.name != "manifest.json" && f.name != "tours.json" }!!
        .sortedBy { it.name }.map { it.readText(Charsets.UTF_8) }
    fun manifest(): String = File(kbDir(), "manifest.json").readText(Charsets.UTF_8)
    val kb: HelpKnowledgeBase by lazy { HelpKb.build(kbFiles(), manifest()) }
    val index: HelpSearchIndex by lazy { HelpSearchIndex(kb) }
    fun fixture(): JSONObject = JSONObject(File("src/test/resources/help_parity.json").takeIf { it.exists() }?.readText(Charsets.UTF_8)
        ?: File("app/src/test/resources/help_parity.json").readText(Charsets.UTF_8))

    fun toMap(json: JSONObject): Map<String, Any?> = json.keys().asSequence().associateWith { toValue(json.get(it)) }
    private fun toValue(v: Any?): Any? = when (v) {
        is JSONObject -> toMap(v)
        is JSONArray -> (0 until v.length()).map { toValue(v.get(it)) }
        JSONObject.NULL -> null
        else -> v
    }

    /** A one-article file around [article] (JSON text), for the hostile-content tests. */
    fun file(vararg articles: String): String = """{"schema_version":1,"articles":[${articles.joinToString(",")}]}"""

    fun article(id: String = "x.test", body: String = "Plain body.", extra: String = "", title: String = "Test", keywords: String = "\"test\"") =
        """{"id":"$id","title":{"en":"$title"},"category":"troubleshooting","platform":"android","app_versions":{"min":"2.0.0","max":null},
        "feature_id":"troubleshooting","difficulty":"beginner","content":{"en":{"summary":"S","body":"$body","steps":[]}},
        "keywords":[$keywords],"experimental":false,"last_verified_commit":"4864226"$extra}"""
}
