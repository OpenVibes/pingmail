package com.openvibes.smartmail

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.withLink
import androidx.compose.ui.text.withStyle

/**
 * A small Markdown reader for mail bodies: headings, lists (also numbered and task lists), block quotes, fenced code,
 * rules, tables (shown as monospace), and inline bold, italic, strike, `code`, links and bare URLs.
 * There is no HTML: tags are shown as typed. Only http(s) and mailto links become links; anything else
 * (javascript:, data:, file:, intent:) is shown as its plain label. Backslash escapes work as in CommonMark.
 */

data class Run(
    val text: String,
    val bold: Boolean = false,
    val italic: Boolean = false,
    val code: Boolean = false,
    val strike: Boolean = false,
    val link: String? = null,
)

sealed class MdBlock {
    data class Heading(val level: Int, val runs: List<Run>) : MdBlock()
    data class Para(val runs: List<Run>) : MdBlock()
    data class Item(val mark: String, val depth: Int, val runs: List<Run>) : MdBlock()
    data class Quote(val runs: List<Run>) : MdBlock()
    data class Code(val text: String, val lang: String = "") : MdBlock()
    data class Table(val text: String) : MdBlock()
    data object Rule : MdBlock()
}

object Md {
    private const val PUNCT = "\\`*_{}[]()#+-.!|~<>\"'"

    /** A link target the app is willing to open, or null. */
    fun safeUrl(raw: String): String? {
        val u = raw.trim().removeSurrounding("<", ">")
        val lower = u.lowercase()
        if (u.any { it.isWhitespace() || it.code < 32 }) return null
        return if (lower.startsWith("http://") || lower.startsWith("https://") || lower.startsWith("mailto:")) u else null
    }

    fun blocks(text: String): List<MdBlock> {
        val out = ArrayList<MdBlock>()
        val lines = text.replace("\r\n", "\n").replace('\r', '\n').split('\n')
        val para = ArrayList<String>()
        val quote = ArrayList<String>()
        fun flushPara() { if (para.isNotEmpty()) { out += MdBlock.Para(inline(para.joinToString("\n"))); para.clear() } }
        fun flushQuote() { if (quote.isNotEmpty()) { out += MdBlock.Quote(inline(quote.joinToString("\n"))); quote.clear() } }
        fun flush() { flushPara(); flushQuote() }
        var i = 0
        while (i < lines.size) {
            val line = lines[i]
            val t = line.trim()
            val fence = Regex("^(`{3,}|~{3,})\\s*([\\w+-]*)").find(t)
            when {
                fence != null && line.indexOf(t) < 4 -> {
                    flush()
                    val mark = fence.groupValues[1]
                    val body = ArrayList<String>()
                    i++
                    while (i < lines.size && !lines[i].trim().startsWith(mark)) { body += lines[i]; i++ }
                    out += MdBlock.Code(body.joinToString("\n"), fence.groupValues[2])
                }
                t.isEmpty() -> flush()
                Regex("^#{1,6}\\s").containsMatchIn(t) || Regex("^#{1,6}$").matches(t) -> {
                    flush()
                    val level = t.takeWhile { it == '#' }.length
                    out += MdBlock.Heading(level, inline(t.drop(level).trim().trimEnd('#').trim()))
                }
                Regex("^([-*_])(\\s*\\1){2,}$").matches(t) -> { flush(); out += MdBlock.Rule }
                t.startsWith(">") -> { flushPara(); quote += t.removePrefix(">").removePrefix(" ") }
                t.startsWith("|") && t.length > 1 -> {
                    flush()
                    val rows = ArrayList<String>()
                    while (i < lines.size && lines[i].trim().startsWith("|")) { rows += lines[i].trim(); i++ }
                    out += MdBlock.Table(table(rows))
                    continue
                }
                else -> {
                    val item = Regex("^(\\s*)([-*+]|\\d{1,9}[.)])\\s+(.*)$").find(line)
                    if (item != null) {
                        flush()
                        val depth = (item.groupValues[1].replace("\t", "    ").length / 2).coerceAtMost(4)
                        var mark = item.groupValues[2]
                        var body = item.groupValues[3]
                        if (mark.last() == ')') mark = mark.dropLast(1) + "."
                        if (!mark[0].isDigit()) mark = "•"
                        val task = Regex("^\\[([ xX])]\\s+").find(body)
                        if (task != null) {
                            mark = if (task.groupValues[1] == " ") "☐" else "☑"
                            body = body.substring(task.range.last + 1)
                        }
                        out += MdBlock.Item(mark, depth, inline(body))
                    } else {
                        flushQuote()
                        para += line.trimEnd().removeSuffix("\\")
                    }
                }
            }
            i++
        }
        flush()
        return out
    }

    /** Pipe tables as aligned monospace text; the |---| separator row is dropped. */
    private fun table(rows: List<String>): String {
        val cells = rows.filterNot { Regex("^\\|[\\s:|-]+\\|?$").matches(it) }
            .map { r -> r.trim('|').split('|').map { strip(it.trim()) } }
        val n = cells.maxOfOrNull { it.size } ?: 0
        val widths = (0 until n).map { c -> cells.maxOf { it.getOrElse(c) { "" }.length } }
        return cells.joinToString("\n") { r -> (0 until n).joinToString("  ") { c -> r.getOrElse(c) { "" }.padEnd(widths[c]) }.trimEnd() }
    }

    /** The text of some Markdown with its marks removed. */
    fun strip(s: String): String = inline(s).joinToString("") { it.text }

    fun inline(text: String): List<Run> {
        val out = ArrayList<Run>()
        parse(text, Run(""), out)
        // Merge neighbours with the same style.
        val merged = ArrayList<Run>()
        for (r in out) {
            if (r.text.isEmpty()) continue
            val last = merged.lastOrNull()
            if (last != null && last.copy(text = "") == r.copy(text = "")) merged[merged.lastIndex] = last.copy(text = last.text + r.text)
            else merged += r
        }
        return merged
    }

    private fun parse(s: String, style: Run, out: MutableList<Run>) {
        val plain = StringBuilder()
        fun push() { if (plain.isNotEmpty()) { out += style.copy(text = plain.toString()); plain.clear() } }
        var i = 0
        while (i < s.length) {
            val c = s[i]
            // \* → a literal *
            if (c == '\\' && i + 1 < s.length && s[i + 1] in PUNCT) { plain.append(s[i + 1]); i += 2; continue }
            // `code` (any number of backticks; inside is literal)
            if (c == '`') {
                val ticks = s.substring(i).takeWhile { it == '`' }
                val end = s.indexOf(ticks, i + ticks.length)
                if (end > 0) {
                    push()
                    out += style.copy(text = s.substring(i + ticks.length, end).let { if (it.startsWith(" ") && it.endsWith(" ") && it.isNotBlank()) it.substring(1, it.length - 1) else it }, code = true)
                    i = end + ticks.length
                    continue
                }
                plain.append(ticks); i += ticks.length; continue
            }
            // **bold**, __bold__, ~~strike~~
            if ((c == '*' || c == '_' || c == '~') && s.startsWith("$c$c", i) && i + 2 < s.length && !s[i + 2].isWhitespace() &&
                (c != '_' || i == 0 || !s[i - 1].isLetterOrDigit())) {
                val mark = "$c$c"
                val end = closing(s, mark, i + 2)
                if (end > i + 2) {
                    push()
                    val inner = s.substring(i + 2, end)
                    parse(inner, if (c == '~') style.copy(strike = true) else style.copy(bold = true), out)
                    i = end + 2
                    continue
                }
            }
            // *italic*, _italic_
            if ((c == '*' || c == '_') && i + 1 < s.length && !s[i + 1].isWhitespace() && s[i + 1] != c &&
                (c != '_' || i == 0 || !s[i - 1].isLetterOrDigit())) {
                val end = closing(s, c.toString(), i + 1)
                if (end > i + 1 && (c != '_' || end + 1 >= s.length || !s[end + 1].isLetterOrDigit())) {
                    push()
                    parse(s.substring(i + 1, end), style.copy(italic = true), out)
                    i = end + 1
                    continue
                }
            }
            // [label](url) and ![alt](url)
            val image = c == '!' && i + 1 < s.length && s[i + 1] == '['
            if (c == '[' || image) {
                val open = if (image) i + 1 else i
                val close = bracket(s, open)
                if (close > 0 && close + 1 < s.length && s[close + 1] == '(') {
                    val end = paren(s, close + 1)
                    if (end > 0) {
                        push()
                        val label = s.substring(open + 1, close)
                        val target = s.substring(close + 2, end).trim().substringBefore(' ')
                        val url = safeUrl(target)
                        val shown = label.ifEmpty { target }
                        if (url != null) parse(shown, style.copy(link = url), out)
                        else parse(shown, style, out)
                        i = end + 1
                        continue
                    }
                }
            }
            // <https://…> and bare https://… links
            if (c == '<') {
                val end = s.indexOf('>', i)
                val url = if (end > 0) safeUrl(s.substring(i + 1, end)) else null
                if (url != null && !url.startsWith("mailto:")) {
                    push(); out += style.copy(text = url, link = url); i = end + 1; continue
                }
            }
            if ((c == 'h' || c == 'H') && (i == 0 || !s[i - 1].isLetterOrDigit()) &&
                (s.startsWith("http://", i, true) || s.startsWith("https://", i, true)) && style.link == null) {
                var end = i
                while (end < s.length && !s[end].isWhitespace() && s[end] != '<' && s[end] != '"') end++
                while (end > i && s[end - 1] in ".,;:!?)'*_") {
                    if (s[end - 1] == ')' && s.substring(i, end).count { it == '(' } >= s.substring(i, end).count { it == ')' }) break
                    end--
                }
                val url = safeUrl(s.substring(i, end))
                if (url != null && url.length > 8) { push(); out += style.copy(text = url, link = url); i = end; continue }
            }
            plain.append(c)
            i++
        }
        push()
    }

    /** Where [mark] closes, from [from]: not escaped, not after a space. -1 if it never does. */
    private fun closing(s: String, mark: String, from: Int): Int {
        var j = from
        while (j < s.length) {
            if (s[j] == '\\') { j += 2; continue }
            if (s[j] == '`') { val e = s.indexOf('`', j + 1); if (e > 0) { j = e + 1; continue } }
            if (s.startsWith(mark, j) && j > from && !s[j - 1].isWhitespace()) {
                if (mark.length == 1 && j + 1 < s.length && s[j + 1] == mark[0]) { j += 2; continue }
                return j
            }
            j++
        }
        return -1
    }

    private fun paren(s: String, open: Int): Int {
        var depth = 0
        var j = open
        while (j < s.length) {
            when (s[j]) {
                '\\' -> j++
                '(' -> depth++
                ')' -> { depth--; if (depth == 0) return j }
            }
            j++
        }
        return -1
    }

    private fun bracket(s: String, open: Int): Int {
        var depth = 0
        var j = open
        while (j < s.length) {
            when (s[j]) {
                '\\' -> j++
                '[' -> depth++
                ']' -> { depth--; if (depth == 0) return j }
            }
            j++
        }
        return -1
    }
}

/** Colours the renderer needs; the UI passes its palette. */
data class MdColors(val text: Color, val link: Color, val codeBg: Color, val codeText: Color)

/** Runs → an AnnotatedString with styles and clickable links (opened by the platform's URI handler). */
fun annotate(runs: List<Run>, colors: MdColors): AnnotatedString = buildAnnotatedString {
    for (r in runs) {
        val style = SpanStyle(
            fontWeight = if (r.bold) FontWeight.SemiBold else null,
            fontStyle = if (r.italic) FontStyle.Italic else null,
            fontFamily = if (r.code) FontFamily.Monospace else null,
            background = if (r.code) colors.codeBg else Color.Unspecified,
            color = if (r.code) colors.codeText else Color.Unspecified,
            textDecoration = if (r.strike) TextDecoration.LineThrough else null,
        )
        if (r.link != null) {
            withLink(LinkAnnotation.Url(r.link, TextLinkStyles(SpanStyle(color = colors.link, textDecoration = TextDecoration.Underline)))) {
                withStyle(style) { append(r.text) }
            }
        } else withStyle(style) { append(r.text) }
    }
}
