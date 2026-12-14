package com.openvibes.smartmail.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

/** Calm dark palette matching the Smart Mail web app: flat surfaces, crisp lines, no gradients or glows. */
object C {
    val bg = Color(0xFF0B0F10)
    val surface = Color(0xFF121718)
    val surface2 = Color(0xFF171E20)
    val line = Color(0xFF1E2628)
    val line2 = Color(0xFF2B3639)
    val text = Color(0xFFE7ECEC)
    val muted = Color(0xFF8B9798)
    val faint = Color(0xFF5D696B)
    val accent = Color(0xFF22C7B8)
    val accentInk = Color(0xFF061B19)
    val accentSoft = Color(0xFF122626)
    val success = Color(0xFF7BD88F)
    val urgent = Color(0xFFFF5A5F)
    val urgentSoft = Color(0xFF291416)
    val high = Color(0xFFF2B84B)
    val highSoft = Color(0xFF261F12)

    fun priority(p: String): Color = when (p) {
        "urgent" -> urgent
        "high" -> high
        "low" -> faint
        else -> muted
    }

    fun prioritySoft(p: String): Color = when (p) {
        "urgent" -> urgentSoft
        "high" -> highSoft
        else -> surface2
    }
}

val Mono = FontFamily.Monospace

@Composable
fun SmartMailTheme(content: @Composable () -> Unit) {
    val scheme = darkColorScheme(
        primary = C.accent,
        onPrimary = C.accentInk,
        primaryContainer = C.accentSoft,
        onPrimaryContainer = C.accent,
        secondary = C.accent,
        onSecondary = C.accentInk,
        secondaryContainer = C.surface2,
        onSecondaryContainer = C.text,
        background = C.bg,
        onBackground = C.text,
        surface = C.bg,
        onSurface = C.text,
        surfaceVariant = C.surface,
        onSurfaceVariant = C.muted,
        surfaceContainerLowest = C.bg,
        surfaceContainerLow = C.surface,
        surfaceContainer = C.surface,
        surfaceContainerHigh = C.surface2,
        surfaceContainerHighest = C.surface2,
        outline = C.line2,
        outlineVariant = C.line,
        error = C.urgent,
        onError = C.bg,
    )
    val base = Typography()
    val type = base.copy(
        headlineSmall = base.headlineSmall.copy(fontWeight = FontWeight.SemiBold, letterSpacing = (-0.4).sp, color = C.text),
        titleLarge = base.titleLarge.copy(fontWeight = FontWeight.SemiBold, letterSpacing = (-0.2).sp, color = C.text),
        titleMedium = base.titleMedium.copy(fontWeight = FontWeight.SemiBold, color = C.text),
        labelSmall = TextStyle(fontFamily = Mono, fontSize = 11.sp, letterSpacing = 0.8.sp, color = C.muted),
    )
    MaterialTheme(colorScheme = scheme, typography = type, content = content)
}
