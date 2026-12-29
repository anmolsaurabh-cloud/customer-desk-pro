package com.customerdesk.pro

import android.animation.ValueAnimator
import android.annotation.SuppressLint
import android.app.Activity
import android.app.Dialog
import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Typeface
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.GradientDrawable
import android.text.InputType
import android.text.TextUtils
import android.util.Base64
import android.util.TypedValue
import android.view.GestureDetector
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.view.animation.OvershootInterpolator
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.PopupWindow
import android.widget.ScrollView
import android.widget.TextView
import androidx.core.content.res.ResourcesCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.widget.TextViewCompat
import com.google.android.material.bottomnavigation.BottomNavigationView
import com.google.android.material.card.MaterialCardView
import com.google.android.material.navigation.NavigationBarView
import com.google.android.material.textfield.TextInputEditText
import com.google.android.material.textfield.TextInputLayout
import org.json.JSONArray
import org.json.JSONObject
import com.google.zxing.BarcodeFormat
import com.google.zxing.qrcode.QRCodeWriter
import eightbitlab.com.blurview.BlurTarget
import eightbitlab.com.blurview.BlurView
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * Customer Desk Pro — Frosted Glass UI Kit (v4.1).
 * Custom translucent frosted dialogs & menus (zero stock gray chrome),
 * theme color-mix button feedback, 3D swipe-to-flip CR80 ID Card,
 * and 4-corner projective perspective document alignment.
 */
object UiKit {

    data class Palette(
        val dark: Boolean,
        val bg: Int,
        val card: Int,
        val cardAlt: Int,
        val border: Int,
        val cyan: Int,
        val indigo: Int,
        val emerald: Int,
        val amber: Int,
        val rose: Int,
        val text: Int,
        val muted: Int,
    )

    val THEME_CHOICES: List<Pair<String, String>> = listOf(
        "frost-obsidian" to "Frost Obsidian",
        "crystal-mist" to "Crystal Mist",
        "aurora-velvet" to "Aurora Velvet",
        "emerald-glass" to "Emerald Glass",
    )

    @Volatile
    private var currentPalette: Palette = paletteByName("frost-obsidian")

    fun palette(dark: Boolean): Palette = paletteByName(if (dark) "frost-obsidian" else "crystal-mist")

    fun paletteByName(name: String): Palette {
        val p = when (name.lowercase()) {
            "ocean" -> Palette(
                dark = true,
                bg = Color.parseColor("#041320"),
                card = Color.parseColor("#C208263D"),
                cardAlt = Color.parseColor("#D90C3B5E"),
                border = Color.parseColor("#5C38BDF8"),
                cyan = Color.parseColor("#22D3EE"),
                indigo = Color.parseColor("#0284C7"),
                emerald = Color.parseColor("#10B981"),
                amber = Color.parseColor("#F59E0B"),
                rose = Color.parseColor("#FB7185"),
                text = Color.parseColor("#F0F9FF"),
                muted = Color.parseColor("#93C5FD"),
            )
            "emerald", "emerald-glass" -> Palette(
                dark = true,
                bg = Color.parseColor("#031512"),
                card = Color.parseColor("#BC07241E"),
                cardAlt = Color.parseColor("#D40B342C"),
                border = Color.parseColor("#52A7F3D0"),
                cyan = Color.parseColor("#34D399"),
                indigo = Color.parseColor("#0D9488"),
                emerald = Color.parseColor("#10B981"),
                amber = Color.parseColor("#FBBF24"),
                rose = Color.parseColor("#FB7185"),
                text = Color.parseColor("#ECFDF5"),
                muted = Color.parseColor("#A7F3D0"),
            )
            "royal", "aurora-velvet" -> Palette(
                dark = true,
                bg = Color.parseColor("#0B0618"),
                card = Color.parseColor("#BC1A0F34"),
                cardAlt = Color.parseColor("#D426164A"),
                border = Color.parseColor("#52E9D5FF"),
                cyan = Color.parseColor("#E879F9"),
                indigo = Color.parseColor("#8B5CF6"),
                emerald = Color.parseColor("#34D399"),
                amber = Color.parseColor("#FBBF24"),
                rose = Color.parseColor("#FB7185"),
                text = Color.parseColor("#FAF5FF"),
                muted = Color.parseColor("#C4B5FD"),
            )
            "daylight", "crystal-mist" -> Palette(
                dark = false,
                bg = Color.parseColor("#EDF3FA"),
                card = Color.parseColor("#D6FFFFFF"),
                cardAlt = Color.parseColor("#EBEEF6FF"),
                border = Color.parseColor("#380F172A"),
                cyan = Color.parseColor("#0284C7"),
                indigo = Color.parseColor("#4F46E5"),
                emerald = Color.parseColor("#059669"),
                amber = Color.parseColor("#D97706"),
                rose = Color.parseColor("#E11D48"),
                text = Color.parseColor("#0F172A"),
                muted = Color.parseColor("#475569"),
            )
            else -> Palette( // frost-obsidian
                dark = true,
                bg = Color.parseColor("#050811"),
                card = Color.parseColor("#C20F172A"),
                cardAlt = Color.parseColor("#D6141F38"),
                border = Color.parseColor("#42E2E8F0"),
                cyan = Color.parseColor("#38BDF8"),
                indigo = Color.parseColor("#818CF8"),
                emerald = Color.parseColor("#34D399"),
                amber = Color.parseColor("#FBBF24"),
                rose = Color.parseColor("#FB7185"),
                text = Color.parseColor("#F8FAFC"),
                muted = Color.parseColor("#94A3B8"),
            )
        }
        currentPalette = p
        return p
    }

    fun fontRegular(ctx: Context): Typeface =
        ResourcesCompat.getFont(ctx, R.font.jakarta_regular) ?: Typeface.DEFAULT

    fun fontSemiBold(ctx: Context): Typeface =
        ResourcesCompat.getFont(ctx, R.font.jakarta_semibold) ?: Typeface.DEFAULT_BOLD

    fun fontBold(ctx: Context): Typeface =
        ResourcesCompat.getFont(ctx, R.font.jakarta_bold) ?: Typeface.DEFAULT_BOLD

    fun fontMono(ctx: Context): Typeface =
        ResourcesCompat.getFont(ctx, R.font.jetbrains_mono_bold) ?: Typeface.MONOSPACE

    fun mixColors(c1: Int, c2: Int, ratio: Float, alpha: Int = Color.alpha(c1)): Int {
        val t = ratio.coerceIn(0f, 1f)
        val r = (Color.red(c1) * (1f - t) + Color.red(c2) * t).roundToInt().coerceIn(0, 255)
        val g = (Color.green(c1) * (1f - t) + Color.green(c2) * t).roundToInt().coerceIn(0, 255)
        val b = (Color.blue(c1) * (1f - t) + Color.blue(c2) * t).roundToInt().coerceIn(0, 255)
        return Color.argb(alpha.coerceIn(0, 255), r, g, b)
    }

    fun auroraBackground(p: Palette): GradientDrawable = GradientDrawable(
        GradientDrawable.Orientation.TL_BR,
        intArrayOf(
            mixColors(p.bg, p.cyan, if (p.dark) 0.08f else 0.06f, 255),
            p.bg,
            mixColors(p.bg, p.indigo, if (p.dark) 0.10f else 0.07f, 255),
        ),
    )

    fun frostedBlurBar(ctx: Context, p: Palette, target: BlurTarget, blurRadius: Float = 20f): BlurView =
        BlurView(ctx).apply {
            val overlay = if (p.dark) Color.argb(150, Color.red(p.bg), Color.green(p.bg), Color.blue(p.bg))
            else Color.argb(175, 255, 255, 255)
            setupWith(target)
                .setFrameClearDrawable(auroraBackground(p))
                .setBlurRadius(blurRadius)
                .setOverlayColor(overlay)
                .setBlurAutoUpdate(true)
        }

    fun frostedSurfaceDrawable(
        ctx: Context,
        p: Palette,
        accent: Int,
        radiusDp: Int = 14,
        mixRatio: Float = 0.24f,
    ): GradientDrawable {
        val baseGlass = if (p.dark) Color.argb(165, Color.red(p.card), Color.green(p.card), Color.blue(p.card))
        else Color.argb(215, 255, 255, 255)
        val fill = mixColors(baseGlass, accent, mixRatio, Color.alpha(baseGlass))
        val rim = mixColors(p.border, accent, 0.45f, if (p.dark) 128 else 96)
        return GradientDrawable().apply {
            setColor(fill)
            cornerRadius = dpf(ctx, radiusDp.toFloat())
            setStroke(dp(ctx, 1), rim)
        }
    }

    @SuppressLint("ClickableViewAccessibility")
    fun attachFrostedTouch(
        v: View,
        p: Palette,
        idleFill: Int,
        idleStroke: Int,
        radiusDp: Int,
        strokeDp: Int = 1,
    ) {
        val glass = GradientDrawable().apply {
            setColor(idleFill)
            cornerRadius = dpf(v.context, radiusDp.toFloat())
            if (strokeDp > 0) setStroke(dp(v.context, strokeDp), idleStroke)
        }
        v.background = glass
        val themeGlow = mixColors(p.cyan, p.indigo, 0.45f, 255)
        val activeFill = mixColors(idleFill, themeGlow, 0.48f, (Color.alpha(idleFill) + 46).coerceAtMost(245))
        val activeStroke = mixColors(idleStroke, p.cyan, 0.72f, 215)
        var anim: ValueAnimator? = null

        fun animateTo(pressed: Boolean) {
            anim?.cancel()
            val start = if (pressed) 0f else 1f
            val end = if (pressed) 1f else 0f
            anim = ValueAnimator.ofFloat(start, end).apply {
                duration = if (pressed) 105L else 210L
                addUpdateListener { va ->
                    val t = va.animatedValue as Float
                    glass.setColor(mixColors(idleFill, activeFill, t, mixAlpha(Color.alpha(idleFill), Color.alpha(activeFill), t)))
                    if (strokeDp > 0) {
                        glass.setStroke(dp(v.context, strokeDp), mixColors(idleStroke, activeStroke, t, mixAlpha(Color.alpha(idleStroke), Color.alpha(activeStroke), t)))
                    }
                }
                start()
            }
        }

        v.setOnTouchListener { target, ev ->
            when (ev.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    target.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                    animateTo(true)
                    target.animate().scaleX(0.955f).scaleY(0.955f).setDuration(90).start()
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    animateTo(false)
                    target.animate()
                        .scaleX(1f)
                        .scaleY(1f)
                        .setDuration(190)
                        .setInterpolator(OvershootInterpolator(1.5f))
                        .start()
                }
            }
            false
        }
    }

    private fun mixAlpha(a1: Int, a2: Int, t: Float): Int =
        (a1 + (a2 - a1) * t).roundToInt().coerceIn(0, 255)

    @SuppressLint("ClickableViewAccessibility")
    fun attachSpringTouch(v: View) {
        val p = currentPalette
        v.setOnTouchListener { target, ev ->
            when (ev.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    target.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                    target.animate().scaleX(0.96f).scaleY(0.96f).setDuration(90).start()
                    (target as? MaterialCardView)?.let { mc ->
                        mc.strokeColor = mixColors(p.border, p.cyan, 0.72f, 220)
                    }
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    target.animate()
                        .scaleX(1f)
                        .scaleY(1f)
                        .setDuration(190)
                        .setInterpolator(OvershootInterpolator(1.5f))
                        .start()
                    (target as? MaterialCardView)?.let { mc ->
                        mc.strokeColor = p.border
                    }
                }
            }
            false
        }
    }

    fun encodeQrBitmap(text: String, sizePx: Int = 220): Bitmap? = try {
        val matrix = QRCodeWriter().encode(text, BarcodeFormat.QR_CODE, sizePx, sizePx)
        val bmp = Bitmap.createBitmap(sizePx, sizePx, Bitmap.Config.RGB_565)
        for (x in 0 until sizePx) {
            for (y in 0 until sizePx) {
                bmp.setPixel(x, y, if (matrix.get(x, y)) Color.parseColor("#0B132B") else Color.WHITE)
            }
        }
        bmp
    } catch (_: Exception) {
        null
    }

    fun dp(ctx: Context, v: Int): Int = (v * ctx.resources.displayMetrics.density).toInt()
    fun dpf(ctx: Context, v: Float): Float = v * ctx.resources.displayMetrics.density

    fun roundedBg(fill: Int, stroke: Int, radiusDp: Int = 14, strokeDp: Int = 1, ctx: Context): GradientDrawable =
        GradientDrawable().apply {
            setColor(fill)
            cornerRadius = dpf(ctx, radiusDp.toFloat())
            if (strokeDp > 0) setStroke(dp(ctx, strokeDp), stroke)
        }

    fun card(ctx: Context, p: Palette, radiusDp: Int = 16): MaterialCardView =
        MaterialCardView(ctx).apply {
            radius = dpf(ctx, radiusDp.toFloat())
            setCardBackgroundColor(p.card)
            strokeColor = p.border
            strokeWidth = dp(ctx, 1)
            cardElevation = dpf(ctx, 1.5f)
        }

    /** Apply frosted glass pill styling & theme color-mix touch feedback. */
    fun stylePillBtn(
        btn: TextView,
        bgColor: Int,
        fgColor: Int = Color.WHITE,
        compact: Boolean = false,
    ) {
        val ctx = btn.context
        val p = currentPalette
        val isNeutral = bgColor == p.cardAlt || bgColor == p.card || Color.alpha(bgColor) < 100
        val baseGlass = if (p.dark) Color.argb(170, Color.red(p.card), Color.green(p.card), Color.blue(p.card))
        else Color.argb(220, 255, 255, 255)
        val idleFill = if (isNeutral) {
            mixColors(baseGlass, p.cyan, 0.08f, if (p.dark) 172 else 224)
        } else {
            mixColors(baseGlass, bgColor, if (p.dark) 0.34f else 0.24f, if (p.dark) 192 else 232)
        }
        val idleStroke = if (isNeutral) p.border else mixColors(p.border, bgColor, 0.65f, 168)
        val resolvedFg = if (!p.dark) {
            if (isNeutral) p.text else bgColor
        } else {
            if (isNeutral) fgColor else Color.WHITE
        }
        btn.setTextColor(resolvedFg)
        btn.textSize = if (compact) 12.5f else 13.5f
        btn.typeface = fontBold(ctx)
        btn.minHeight = dp(ctx, if (compact) 38 else 46)
        btn.setPadding(dp(ctx, if (compact) 12 else 18), dp(ctx, 8), dp(ctx, if (compact) 12 else 18), dp(ctx, 8))
        attachFrostedTouch(btn, p, idleFill, idleStroke, if (compact) 12 else 15, 1)
    }

    /** Frosted glass pill button with theme color-mix glow on press. */
    fun pillBtn(
        ctx: Context,
        label: String,
        bgColor: Int,
        fgColor: Int = Color.WHITE,
        compact: Boolean = false,
    ): TextView = TextView(ctx).apply {
        text = label
        gravity = Gravity.CENTER
        maxLines = 1
        ellipsize = TextUtils.TruncateAt.END
        isClickable = true
        isFocusable = true
        stylePillBtn(this, bgColor, fgColor, compact)
    }

    fun iconSquareBtn(
        ctx: Context,
        resId: Int,
        bgColor: Int,
        tintColor: Int,
        sizeDp: Int = 38,
    ): ImageView = ImageView(ctx).apply {
        val p = currentPalette
        val sz = dp(ctx, sizeDp)
        val pad = dp(ctx, 9)
        setImageResource(resId)
        setColorFilter(tintColor)
        scaleType = ImageView.ScaleType.FIT_CENTER
        setPadding(pad, pad, pad, pad)
        isClickable = true
        isFocusable = true
        layoutParams = LinearLayout.LayoutParams(sz, sz)
        val idleFill = if (Color.alpha(bgColor) < 90) {
            mixColors(p.cardAlt, tintColor, 0.14f, if (p.dark) 150 else 210)
        } else {
            mixColors(p.card, bgColor, 0.30f, if (p.dark) 175 else 225)
        }
        val idleStroke = mixColors(p.border, tintColor, 0.45f, 140)
        attachFrostedTouch(this, p, idleFill, idleStroke, 12, 1)
    }

    // ── Custom Frosted Glass Menus & Dialogs (Zero System Gray) ─────────────

    data class FrostedMenuItem(
        val id: Int,
        val label: String,
        val iconRes: Int = 0,
        val tint: Int = 0,
    )

    fun showFrostedMenu(
        anchor: View,
        p: Palette,
        items: List<FrostedMenuItem>,
        onSelect: (Int) -> Unit,
    ) {
        val ctx = anchor.context
        val d = { v: Int -> dp(ctx, v) }
        val glassPanel = LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            val panelBg = mixColors(p.bg, p.card, 0.55f, if (p.dark) 242 else 248)
            val rim = mixColors(p.border, p.cyan, 0.35f, 160)
            background = roundedBg(panelBg, rim, 18, 1, ctx)
            setPadding(d(6), d(6), d(6), d(6))
            elevation = dpf(ctx, 16f)
        }

        val popup = PopupWindow(
            glassPanel,
            d(236),
            ViewGroup.LayoutParams.WRAP_CONTENT,
            true,
        ).apply {
            isOutsideTouchable = true
            setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
            elevation = dpf(ctx, 16f)
        }

        items.forEachIndexed { idx, item ->
            val row = LinearLayout(ctx).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                isClickable = true
                isFocusable = true
                setPadding(d(12), d(10), d(12), d(10))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { if (idx < items.lastIndex) bottomMargin = d(3) }
            }
            val rowTint = if (item.tint != 0) item.tint else p.cyan
            if (item.iconRes != 0) {
                row.addView(ImageView(ctx).apply {
                    setImageResource(item.iconRes)
                    setColorFilter(rowTint)
                    layoutParams = LinearLayout.LayoutParams(d(18), d(18)).apply { rightMargin = d(10) }
                })
            }
            row.addView(TextView(ctx).apply {
                text = item.label
                textSize = 13.5f
                typeface = fontSemiBold(ctx)
                setTextColor(if (item.tint == p.rose) p.rose else p.text)
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            })
            val idle = mixColors(p.cardAlt, rowTint, 0.08f, if (p.dark) 125 else 185)
            attachFrostedTouch(row, p, idle, Color.TRANSPARENT, 12, 0)
            row.setOnClickListener {
                popup.dismiss()
                onSelect(item.id)
            }
            glassPanel.addView(row)
        }

        glassPanel.alpha = 0f
        glassPanel.scaleX = 0.92f
        glassPanel.scaleY = 0.92f
        popup.showAsDropDown(anchor, -d(180), d(6))
        glassPanel.animate().alpha(1f).scaleX(1f).scaleY(1f).setDuration(150).start()
    }

    data class FrostedAction(
        val label: String,
        val accentColor: Int,
        val closesDialog: Boolean = true,
        val onClick: (Dialog) -> Unit,
    )

    fun frostedDialog(
        ctx: Context,
        p: Palette,
        title: String,
        body: View,
        actions: List<FrostedAction> = emptyList(),
        cancelable: Boolean = true,
    ): Dialog {
        val d = { v: Int -> dp(ctx, v) }
        val dlg = Dialog(ctx, android.R.style.Theme_Translucent_NoTitleBar)
        dlg.setCancelable(cancelable)
        dlg.window?.apply {
            setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
            addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND)
            setDimAmount(0.58f)
            if (android.os.Build.VERSION.SDK_INT >= 31) {
                try {
                    addFlags(WindowManager.LayoutParams.FLAG_BLUR_BEHIND)
                    attributes = attributes.also { it.blurBehindRadius = 28 }
                } catch (_: Throwable) {}
            }
            setLayout(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        }

        val scrim = FrameLayout(ctx).apply {
            setPadding(d(18), d(28), d(18), d(28))
            if (cancelable) {
                setOnClickListener { dlg.dismiss() }
            }
        }

        val panelBg = mixColors(p.bg, p.card, 0.50f, if (p.dark) 244 else 248)
        val panelRim = mixColors(p.border, p.cyan, 0.40f, 170)
        val card = LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedBg(panelBg, panelRim, 22, 1, ctx)
            setPadding(d(18), d(16), d(18), d(16))
            elevation = dpf(ctx, 20f)
            isClickable = true
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.CENTER,
            )
        }

        // Header
        val hdr = LinearLayout(ctx).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(12) }
        }
        hdr.addView(TextView(ctx).apply {
            text = title
            textSize = 16.5f
            typeface = fontBold(ctx)
            setTextColor(p.text)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                rightMargin = d(8)
            }
        })
        if (cancelable) {
            hdr.addView(iconSquareBtn(ctx, R.drawable.ic_close, p.cardAlt, p.muted, 32).apply {
                setOnClickListener { dlg.dismiss() }
            })
        }
        card.addView(hdr)

        // Scroll-safe body
        val maxBodyH = (ctx.resources.displayMetrics.heightPixels * 0.64f).toInt()
        val bodyWrapper = FrameLayout(ctx).apply {
            addView(body)
        }
        val measuredScroll = object : ScrollView(ctx) {
            override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
                super.onMeasure(widthMeasureSpec, MeasureSpec.makeMeasureSpec(maxBodyH, MeasureSpec.AT_MOST))
            }
        }.apply {
            addView(bodyWrapper)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            )
        }
        card.addView(measuredScroll)

        if (actions.isNotEmpty()) {
            val btnRow = LinearLayout(ctx).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.END
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { topMargin = d(14) }
            }
            actions.forEachIndexed { idx, act ->
                btnRow.addView(pillBtn(ctx, act.label, act.accentColor, Color.WHITE, compact = true).apply {
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                        if (idx < actions.lastIndex) rightMargin = d(8)
                    }
                    setOnClickListener {
                        if (act.closesDialog) dlg.dismiss()
                        act.onClick(dlg)
                    }
                })
            }
            card.addView(btnRow)
        }

        scrim.addView(card)
        dlg.setContentView(scrim)
        card.alpha = 0f
        card.scaleX = 0.94f
        card.scaleY = 0.94f
        dlg.show()
        card.animate().alpha(1f).scaleX(1f).scaleY(1f).setDuration(170).start()
        return dlg
    }

    fun showFrostedConfirm(
        ctx: Context,
        p: Palette,
        title: String,
        message: String,
        confirmLabel: String = "Confirm",
        confirmColor: Int = p.rose,
        onConfirm: () -> Unit,
    ) {
        val tv = TextView(ctx).apply {
            text = message
            textSize = 13.5f
            typeface = fontRegular(ctx)
            setTextColor(p.muted)
            setPadding(dp(ctx, 2), dp(ctx, 4), dp(ctx, 2), dp(ctx, 4))
        }
        frostedDialog(
            ctx = ctx,
            p = p,
            title = title,
            body = tv,
            actions = listOf(
                FrostedAction("Cancel", p.cardAlt) {},
                FrostedAction(confirmLabel, confirmColor) { onConfirm() },
            ),
        )
    }

    fun showMultiSelectTilesDialog(
        ctx: Context,
        p: Palette,
        title: String,
        items: List<String>,
        emptyText: String,
        confirmLabel: String = "Delete Selected",
        confirmColor: Int = p.rose,
        onConfirm: (List<String>) -> Unit,
    ) {
        val d = { v: Int -> dp(ctx, v) }
        val col = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL }
        if (items.isEmpty()) {
            col.addView(TextView(ctx).apply {
                text = emptyText
                setTextColor(p.muted)
                textSize = 13.5f
                typeface = fontRegular(ctx)
                setPadding(d(4), d(12), d(4), d(12))
            })
            frostedDialog(ctx, p, title, col, listOf(FrostedAction("Close", p.cardAlt) {}))
            return
        }

        val selected = linkedSetOf<String>()
        val tileViews = linkedMapOf<String, Pair<LinearLayout, ImageView>>()
        var selectAllBtn: TextView? = null
        var actionBtn: TextView? = null

        fun refreshTiles() {
            tileViews.forEach { (name, pair) ->
                val isSel = selected.contains(name)
                val (tile, chk) = pair
                val fill = if (isSel) mixColors(p.card, p.cyan, 0.34f, 200) else mixColors(p.cardAlt, p.text, 0.04f, if (p.dark) 160 else 210)
                val rim = if (isSel) p.cyan else p.border
                attachFrostedTouch(tile, p, fill, rim, 14, if (isSel) 2 else 1)
                chk.setImageResource(if (isSel) R.drawable.ic_check else R.drawable.ic_add)
                chk.setColorFilter(if (isSel) Color.BLACK else p.muted)
                chk.background = roundedBg(if (isSel) p.cyan else p.cardAlt, if (isSel) p.cyan else p.border, 99, 1, ctx)
            }
            actionBtn?.text = "$confirmLabel (${selected.size})"
            selectAllBtn?.text = if (selected.size == items.size) "Clear All" else "Select All"
        }

        selectAllBtn = pillBtn(ctx, "Select All", p.cardAlt, p.cyan, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
            setOnClickListener {
                if (selected.size == items.size) selected.clear() else selected.addAll(items)
                refreshTiles()
            }
        }
        col.addView(selectAllBtn)

        for (item in items) {
            val tile = LinearLayout(ctx).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(d(12), d(11), d(12), d(11))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(8) }
            }
            val chk = ImageView(ctx).apply {
                val sz = d(24)
                layoutParams = LinearLayout.LayoutParams(sz, sz).apply { rightMargin = d(10) }
                setPadding(d(4), d(4), d(4), d(4))
            }
            tile.addView(chk)
            tile.addView(TextView(ctx).apply {
                text = item
                textSize = 14f
                typeface = fontSemiBold(ctx)
                setTextColor(p.text)
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            })
            tile.setOnClickListener {
                if (!selected.add(item)) selected.remove(item)
                refreshTiles()
            }
            tileViews[item] = tile to chk
            col.addView(tile)
        }
        refreshTiles()

        val dlg = frostedDialog(
            ctx = ctx,
            p = p,
            title = title,
            body = col,
            actions = listOf(
                FrostedAction("Cancel", p.cardAlt) {},
                FrostedAction("$confirmLabel (0)", confirmColor, closesDialog = false) { dRef ->
                    if (selected.isEmpty()) return@FrostedAction
                    dRef.dismiss()
                    onConfirm(selected.toList())
                },
            ),
        )
        // Find rightmost action button reference so count updates live
        val root = dlg.window?.decorView
        if (root != null) {
            fun findBtn(v: View) {
                if (v is TextView && v.text.toString().startsWith(confirmLabel)) {
                    actionBtn = v
                } else if (v is ViewGroup) {
                    for (i in 0 until v.childCount) findBtn(v.getChildAt(i))
                }
            }
            findBtn(root)
        }
    }

    fun showThemePickerDialog(
        ctx: Context,
        p: Palette,
        currentKey: String,
        onSelect: (String) -> Unit,
    ) {
        val d = { v: Int -> dp(ctx, v) }
        val col = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL }
        for ((key, title) in THEME_CHOICES) {
            val preview = paletteByName(key)
            val isSel = key.equals(currentKey, ignoreCase = true) ||
                (currentKey == "midnight" && key == "frost-obsidian") ||
                (currentKey == "daylight" && key == "crystal-mist")
            val row = LinearLayout(ctx).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(d(12), d(12), d(12), d(12))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(8) }
            }
            row.addView(View(ctx).apply {
                background = roundedBg(preview.cyan, preview.indigo, 99, 2, ctx)
                layoutParams = LinearLayout.LayoutParams(d(22), d(22)).apply { rightMargin = d(12) }
            })
            row.addView(TextView(ctx).apply {
                text = title
                textSize = 14f
                typeface = fontSemiBold(ctx)
                setTextColor(p.text)
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            })
            if (isSel) {
                row.addView(ImageView(ctx).apply {
                    setImageResource(R.drawable.ic_check)
                    setColorFilter(p.emerald)
                    layoutParams = LinearLayout.LayoutParams(d(18), d(18))
                })
            }
            val fill = if (isSel) mixColors(p.card, p.cyan, 0.28f, 200) else mixColors(p.cardAlt, preview.cyan, 0.08f, if (p.dark) 160 else 210)
            attachFrostedTouch(row, p, fill, if (isSel) p.cyan else p.border, 14, if (isSel) 2 else 1)
            col.addView(row)
        }
        val dlg = frostedDialog(ctx, p, "Choose Frosted Theme", col, listOf(FrostedAction("Close", p.cardAlt) {}))
        for (i in 0 until col.childCount) {
            val child = col.getChildAt(i)
            val key = THEME_CHOICES.getOrNull(i)?.first ?: continue
            child.setOnClickListener {
                dlg.dismiss()
                onSelect(key)
            }
        }
        currentPalette = p
    }

    fun showAboutDialog(ctx: Context, p: Palette, version: String = "4.2.2") {
        val d = { v: Int -> dp(ctx, v) }
        val col = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL }
        val points = listOf(
            "End-to-End Encrypted Vault" to "Documents, thumbnails, personal notes, and profile fields are encrypted locally using AndroidKeyStore + AES-256-GCM and synchronized securely.",
            "Sync-First High-FPS Browser" to "Files are cached locally before appearing in your folders for instant zero-lag Grid, Tile, and List browsing.",
            "Interactive 3D Glass ID Card" to "Swipe horizontally to flip between front identity and back address + scannable QR code, or tap to inspect full-screen.",
            "Document Studio & Alignment" to "4-corner perspective straightening, live crop, rotation, image enhancements, target-KB sizing, and flexible version or copy saving.",
            "Encrypted Notes & To-Dos" to "Keep personal reminders, checklists, and billing records protected inside your encrypted workspace.",
        )
        for ((head, body) in points) {
            val box = LinearLayout(ctx).apply {
                orientation = LinearLayout.VERTICAL
                background = roundedBg(mixColors(p.cardAlt, p.cyan, 0.08f, if (p.dark) 160 else 210), p.border, 14, 1, ctx)
                setPadding(d(12), d(10), d(12), d(10))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(8) }
            }
            box.addView(TextView(ctx).apply {
                text = head
                textSize = 13.5f
                typeface = fontBold(ctx)
                setTextColor(p.cyan)
            })
            box.addView(TextView(ctx).apply {
                text = body
                textSize = 12.2f
                typeface = fontRegular(ctx)
                setTextColor(p.muted)
                setPadding(0, d(3), 0, 0)
            })
            col.addView(box)
        }
        frostedDialog(
            ctx,
            p,
            "About App · v$version",
            col,
            listOf(FrostedAction("Close", p.indigo) {}),
        )
    }

    fun avatarView(ctx: Context, name: String, photoBase64: String?, accent: Int, sizeDp: Int = 44): ImageView =
        ImageView(ctx).apply {
            val sz = dp(ctx, sizeDp)
            layoutParams = LinearLayout.LayoutParams(sz, sz)
            val decoded = decodeDataUrlBitmap(photoBase64)
            val out = Bitmap.createBitmap(sz, sz, Bitmap.Config.ARGB_8888)
            val c = Canvas(out)
            val cx = sz / 2f
            val cy = sz / 2f
            val bgP = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                color = Color.argb(46, Color.red(accent), Color.green(accent), Color.blue(accent))
            }
            c.drawCircle(cx, cy, cx, bgP)
            val strokeP = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                style = Paint.Style.STROKE
                strokeWidth = dpf(ctx, 1.8f)
                color = accent
            }
            c.drawCircle(cx, cy, cx - dpf(ctx, 1f), strokeP)
            if (decoded != null) {
                val path = Path().apply { addCircle(cx, cy, cx - dpf(ctx, 2f), Path.Direction.CW) }
                c.save()
                c.clipPath(path)
                val s = max(sz.toFloat() / decoded.width, sz.toFloat() / decoded.height)
                val dw = decoded.width * s
                val dh = decoded.height * s
                val dx = (sz - dw) / 2f
                val dy = (sz - dh) / 2f
                c.drawBitmap(decoded, null, RectF(dx, dy, dx + dw, dy + dh), Paint(Paint.FILTER_BITMAP_FLAG))
                c.restore()
            } else {
                val initials = name.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }.take(2)
                    .joinToString("") { it.first().uppercaseChar().toString() }.ifEmpty { "U" }
                val tp = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                    color = accent
                    textSize = sz * 0.36f
                    typeface = fontBold(ctx)
                    textAlign = Paint.Align.CENTER
                }
                c.drawText(initials, cx, cy - (tp.descent() + tp.ascent()) / 2f, tp)
            }
            setImageBitmap(out)
        }

    fun applySystemBars(activity: Activity, dark: Boolean) {
        applySystemBars(activity, palette(dark))
    }

    fun applySystemBars(activity: Activity, p: Palette) {
        activity.window.statusBarColor = p.bg
        activity.window.navigationBarColor = p.bg
        activity.window.decorView.setBackgroundColor(p.bg)
        WindowCompat.getInsetsController(activity.window, activity.window.decorView).apply {
            isAppearanceLightStatusBars = !p.dark
            isAppearanceLightNavigationBars = !p.dark
        }
    }

    fun attachSafeInsets(target: View) {
        ViewCompat.setOnApplyWindowInsetsListener(target) { v, insets ->
            val sys = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.ime())
            v.setPadding(sys.left, sys.top, sys.right, sys.bottom)
            insets
        }
        ViewCompat.requestApplyInsets(target)
    }

    fun styledBottomNav(ctx: Context, p: Palette): BottomNavigationView = BottomNavigationView(ctx).apply {
        setBackgroundColor(Color.TRANSPARENT)
        labelVisibilityMode = NavigationBarView.LABEL_VISIBILITY_LABELED
        itemIconTintList = ColorStateList(
            arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf()),
            intArrayOf(p.cyan, p.muted),
        )
        itemTextColor = ColorStateList(
            arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf()),
            intArrayOf(p.cyan, p.muted),
        )
        itemActiveIndicatorColor = ColorStateList.valueOf(
            Color.argb(46, Color.red(p.cyan), Color.green(p.cyan), Color.blue(p.cyan)),
        )
    }

    fun hairlineDivider(ctx: Context, p: Palette): View = View(ctx).apply {
        setBackgroundColor(p.border)
        layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(ctx, 1))
    }

    fun spinnerAdapter(ctx: Context, p: Palette, items: List<String>): android.widget.ArrayAdapter<String> =
        object : android.widget.ArrayAdapter<String>(ctx, android.R.layout.simple_spinner_item, items) {
            override fun getView(position: Int, convertView: View?, parent: ViewGroup): View {
                val tv = (super.getView(position, convertView, parent) as TextView)
                tv.setTextColor(p.text)
                tv.textSize = 13.5f
                tv.typeface = fontSemiBold(ctx)
                tv.setPadding(dp(ctx, 10), dp(ctx, 10), dp(ctx, 10), dp(ctx, 10))
                return tv
            }

            override fun getDropDownView(position: Int, convertView: View?, parent: ViewGroup): View {
                val tv = (super.getDropDownView(position, convertView, parent) as TextView)
                tv.setBackgroundColor(mixColors(p.bg, p.card, 0.7f, 250))
                tv.setTextColor(p.text)
                tv.textSize = 14f
                tv.typeface = fontRegular(ctx)
                tv.setPadding(dp(ctx, 14), dp(ctx, 12), dp(ctx, 14), dp(ctx, 12))
                return tv
            }
        }.apply {
            setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
        }

    fun badge(ctx: Context, label: String, accent: Int, p: Palette): TextView = TextView(ctx).apply {
        text = label
        textSize = 11f
        typeface = fontBold(ctx)
        setTextColor(accent)
        background = roundedBg(Color.argb(38, Color.red(accent), Color.green(accent), Color.blue(accent)), accent, 20, 1, ctx)
        setPadding(dp(ctx, 10), dp(ctx, 4), dp(ctx, 10), dp(ctx, 4))
    }

    fun inputBox(
        ctx: Context,
        p: Palette,
        hint: String,
        initial: String = "",
        password: Boolean = false,
        numeric: Boolean = false,
    ): Pair<TextInputLayout, TextInputEditText> {
        val til = TextInputLayout(ctx).apply {
            this.hint = hint
            boxBackgroundMode = TextInputLayout.BOX_BACKGROUND_OUTLINE
            setBoxCornerRadii(dpf(ctx, 13f), dpf(ctx, 13f), dpf(ctx, 13f), dpf(ctx, 13f))
            boxStrokeColor = p.cyan
            boxBackgroundColor = mixColors(p.cardAlt, p.cyan, 0.04f, if (p.dark) 120 else 190)
            defaultHintTextColor = ColorStateList.valueOf(p.muted)
            hintTextColor = ColorStateList.valueOf(p.cyan)
            if (password) endIconMode = TextInputLayout.END_ICON_PASSWORD_TOGGLE
            setEndIconTintList(ColorStateList.valueOf(p.muted))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = dp(ctx, 10) }
        }
        val edit = TextInputEditText(til.context).apply {
            setText(initial)
            setTextColor(p.text)
            textSize = 14.5f
            typeface = fontRegular(ctx)
            if (password) {
                inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            } else if (numeric) {
                inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL
            }
        }
        til.addView(edit)
        return til to edit
    }

    fun decodeDataUrlBitmap(dataUrl: String?): Bitmap? {
        val s = dataUrl?.trim() ?: return null
        if (s.isEmpty()) return null
        val b64 = if (s.startsWith("data:") && s.contains(",")) s.substringAfter(",") else s
        return try {
            val bytes = Base64.decode(b64, Base64.DEFAULT)
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
        } catch (_: Exception) {
            null
        }
    }

    fun kpiTile(ctx: Context, p: Palette, title: String, value: String, accent: Int): LinearLayout =
        LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            background = frostedSurfaceDrawable(ctx, p, accent, 15, 0.16f)
            setPadding(dp(ctx, 12), dp(ctx, 10), dp(ctx, 12), dp(ctx, 10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(dp(ctx, 4), dp(ctx, 4), dp(ctx, 4), dp(ctx, 4))
            }
            addView(TextView(ctx).apply {
                text = title
                textSize = 11.5f
                typeface = fontRegular(ctx)
                setTextColor(p.muted)
            })
            addView(TextView(ctx).apply {
                text = value
                textSize = 17f
                typeface = fontBold(ctx)
                setTextColor(accent)
                setPadding(0, dp(ctx, 2), 0, 0)
            })
        }

    // ── Sleek 3D Frosted Glass Swipe-to-Flip ID Card ─────────────────────────

    class Cr80IdCardView(
        ctx: Context,
        private val compactMode: Boolean = true,
        private val portraitMode: Boolean = false,
    ) : FrameLayout(ctx) {
        var palette: Palette = currentPalette
        var onChangePhotoClick: (() -> Unit)? = null
        var onCardTap: (() -> Unit)? = null

        var customer: JSONObject = JSONObject()
            set(value) {
                field = value
                bindCustomerData()
            }

        var flipped: Boolean = false
            private set

        private val frontFace: FrameLayout
        private val backFace: FrameLayout
        private var frontInfoCol: LinearLayout? = null
        private var avatarHolder: FrameLayout? = null
        private var nameTv: TextView? = null
        private var uidTv: TextView? = null
        private var fatherTv: TextView? = null
        private var motherTv: TextView? = null
        private var dobTv: TextView? = null
        private var phoneTv: TextView? = null
        private var emailTv: TextView? = null
        private var addrTv: TextView? = null
        private var qrIv: ImageView? = null

        private var downX = 0f
        private var downY = 0f
        private var swiped = false

        init {
            cameraDistance = 10000f * resources.displayMetrics.density
            val p = palette
            val d = { v: Int -> dp(ctx, v) }
            val glassGrad = GradientDrawable(
                GradientDrawable.Orientation.TL_BR,
                intArrayOf(
                    mixColors(p.card, p.cyan, 0.22f, if (p.dark) 215 else 235),
                    mixColors(p.bg, p.indigo, 0.28f, if (p.dark) 225 else 238),
                ),
            ).apply {
                cornerRadius = dpf(ctx, 22f)
                setStroke(d(1), mixColors(p.border, p.cyan, 0.55f, 175))
            }
            background = glassGrad
            elevation = dpf(ctx, 6f)

            // Front Face: Circular Photo + inline Change pill + Name / ID / DOB / Mobile / Email
            frontFace = FrameLayout(ctx).apply {
                layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT)
                setPadding(d(16), d(16), d(16), d(16))
            }
            val frontRow = LinearLayout(ctx).apply {
                orientation = if (portraitMode) LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER
                layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT)
            }

            val leftPhotoCol = LinearLayout(ctx).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER_HORIZONTAL
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply {
                    if (portraitMode) bottomMargin = d(16) else rightMargin = d(14)
                }
            }
            val avFrame = FrameLayout(ctx).apply {
                val sz = d(if (portraitMode) 110 else if (compactMode) 76 else 96)
                layoutParams = LinearLayout.LayoutParams(sz, sz)
            }
            avatarHolder = avFrame
            leftPhotoCol.addView(avFrame)

            val changePill = TextView(ctx).apply {
                text = "Change"
                textSize = 10.5f
                typeface = fontSemiBold(ctx)
                setTextColor(if (p.dark) Color.WHITE else p.text)
                gravity = Gravity.CENTER
                setPadding(d(10), d(3), d(10), d(3))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { topMargin = d(7) }
                attachFrostedTouch(this, p, mixColors(p.cardAlt, p.cyan, 0.25f, 195), mixColors(p.border, p.cyan, 0.6f, 170), 99, 1)
                setOnClickListener { onChangePhotoClick?.invoke() }
            }
            leftPhotoCol.addView(changePill)
            frontRow.addView(leftPhotoCol)

            val infoCol = LinearLayout(ctx).apply {
                orientation = LinearLayout.VERTICAL
                gravity = if (portraitMode) Gravity.CENTER_HORIZONTAL else Gravity.CENTER_VERTICAL
                layoutParams = if (portraitMode) {
                    LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                } else {
                    LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                }
            }
            val infoAlign = if (portraitMode) Gravity.CENTER_HORIZONTAL else Gravity.START
            nameTv = TextView(ctx).apply {
                textSize = if (portraitMode) 20.5f else if (compactMode) 16.5f else 19f
                typeface = fontBold(ctx)
                setTextColor(if (p.dark) Color.WHITE else p.text)
                gravity = infoAlign
                maxLines = 2
                ellipsize = TextUtils.TruncateAt.END
            }
            uidTv = TextView(ctx).apply {
                textSize = if (portraitMode) 14.5f else if (compactMode) 12.5f else 14f
                typeface = fontMono(ctx)
                setTextColor(p.cyan)
                gravity = infoAlign
                setPadding(0, d(2), 0, d(6))
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            }
            fatherTv = TextView(ctx).apply {
                textSize = if (portraitMode) 12.5f else if (compactMode) 10.8f else 12f
                typeface = fontSemiBold(ctx)
                setTextColor(p.text)
                gravity = infoAlign
                setPadding(0, d(1), 0, d(1))
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            }
            motherTv = TextView(ctx).apply {
                textSize = if (portraitMode) 12.5f else if (compactMode) 10.8f else 12f
                typeface = fontRegular(ctx)
                setTextColor(p.muted)
                gravity = infoAlign
                setPadding(0, d(1), 0, d(1))
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            }
            phoneTv = TextView(ctx).apply {
                textSize = if (portraitMode) 13.5f else if (compactMode) 11.5f else 13f
                typeface = fontSemiBold(ctx)
                setTextColor(p.text)
                gravity = infoAlign
                setPadding(0, d(2), 0, d(2))
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            }
            dobTv = TextView(ctx).apply {
                textSize = if (portraitMode) 12.5f else if (compactMode) 11f else 12.5f
                typeface = fontRegular(ctx)
                setTextColor(p.muted)
                gravity = infoAlign
                setPadding(0, d(2), 0, 0)
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            }
            emailTv = TextView(ctx).apply {
                textSize = if (portraitMode) 12.5f else if (compactMode) 11f else 12.5f
                typeface = fontRegular(ctx)
                setTextColor(p.muted)
                gravity = infoAlign
                setPadding(0, d(2), 0, 0)
                maxLines = 2
                ellipsize = TextUtils.TruncateAt.END
            }
            frontInfoCol = infoCol
            infoCol.addView(nameTv)
            infoCol.addView(uidTv)
            infoCol.addView(fatherTv)
            infoCol.addView(motherTv)
            infoCol.addView(phoneTv)
            infoCol.addView(dobTv)
            infoCol.addView(emailTv)
            frontRow.addView(infoCol)
            frontFace.addView(frontRow)

            // Back Face: Adaptive Auto-Fitted Full Address + Crisp QR Code (Zero Overlap)
            backFace = FrameLayout(ctx).apply {
                layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT)
                setPadding(d(16), d(16), d(16), d(16))
                visibility = View.GONE
            }
            val backRow = LinearLayout(ctx).apply {
                orientation = if (portraitMode) LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER
                layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT)
            }
            val addrCol = LinearLayout(ctx).apply {
                orientation = LinearLayout.VERTICAL
                gravity = if (portraitMode) Gravity.CENTER_HORIZONTAL else Gravity.CENTER_VERTICAL
                layoutParams = if (portraitMode) {
                    LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f).apply {
                        topMargin = d(16)
                    }
                } else {
                    LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, 1f).apply {
                        rightMargin = d(12)
                    }
                }
            }
            addrCol.addView(TextView(ctx).apply {
                text = "ADDRESS"
                textSize = 10.5f
                letterSpacing = 0.12f
                typeface = fontBold(ctx)
                setTextColor(p.cyan)
                gravity = if (portraitMode) Gravity.CENTER_HORIZONTAL else Gravity.START
                setPadding(0, 0, 0, d(6))
            })
            addrTv = TextView(ctx).apply {
                setTextColor(if (p.dark) Color.WHITE else p.text)
                typeface = fontSemiBold(ctx)
                gravity = if (portraitMode) Gravity.CENTER_HORIZONTAL else Gravity.START
                maxLines = if (portraitMode) 7 else 5
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    0,
                    1f,
                )
                TextViewCompat.setAutoSizeTextTypeUniformWithConfiguration(
                    this,
                    9,
                    if (portraitMode) 16 else if (compactMode) 14 else 16,
                    1,
                    TypedValue.COMPLEX_UNIT_SP,
                )
            }
            addrCol.addView(addrTv)

            val qrCard = FrameLayout(ctx).apply {
                val qSz = d(if (portraitMode) 142 else if (compactMode) 88 else 112)
                layoutParams = LinearLayout.LayoutParams(qSz, qSz)
                background = roundedBg(Color.WHITE, p.cyan, 16, 1, ctx)
                setPadding(d(6), d(6), d(6), d(6))
            }
            qrIv = ImageView(ctx).apply {
                layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT)
                scaleType = ImageView.ScaleType.FIT_CENTER
            }
            qrCard.addView(qrIv)
            if (portraitMode) {
                backRow.addView(qrCard)
                backRow.addView(addrCol)
            } else {
                backRow.addView(addrCol)
                backRow.addView(qrCard)
            }
            backFace.addView(backRow)

            addView(frontFace)
            addView(backFace)
            bindCustomerData()
        }

        private fun bindCustomerData() {
            val p = palette
            val avSz = if (portraitMode) 110 else if (compactMode) 76 else 96
            val name = customer.optString("full_name", "Customer")
            val uid = customer.optString("user_id", "")
            val photo = customer.optString("photo_base64")
            avatarHolder?.apply {
                removeAllViews()
                addView(avatarView(context, name, photo, p.cyan, avSz))
            }
            nameTv?.text = name
            uidTv?.text = uid

            var father = customer.optString("father_name").trim()
            var mother = customer.optString("mother_name").trim()
            val cfArr = customer.optJSONArray("custom_fields")
            if (cfArr != null && (father.isEmpty() || mother.isEmpty())) {
                for (i in 0 until cfArr.length()) {
                    val obj = cfArr.optJSONObject(i) ?: continue
                    val ck = obj.optString("key").trim().lowercase()
                    val cv = obj.optString("value").trim()
                    if (cv.isEmpty()) continue
                    if (father.isEmpty() && (ck.contains("father") || ck.contains("s/o") || ck.contains("d/o"))) father = cv
                    else if (mother.isEmpty() && ck.contains("mother")) mother = cv
                }
            }

            fatherTv?.text = if (father.isNotEmpty()) "Father: $father" else ""
            fatherTv?.visibility = if (father.isNotEmpty()) View.VISIBLE else View.GONE
            motherTv?.text = if (mother.isNotEmpty()) "Mother: $mother" else ""
            motherTv?.visibility = if (mother.isNotEmpty()) View.VISIBLE else View.GONE
            val ph = customer.optString("phone").trim()
            phoneTv?.text = if (ph.isNotEmpty()) ph else ""
            phoneTv?.visibility = if (ph.isNotEmpty()) View.VISIBLE else View.GONE
            val dob = customer.optString("dob").trim()
            dobTv?.text = if (dob.isNotEmpty()) "DOB: $dob" else ""
            dobTv?.visibility = if (dob.isNotEmpty()) View.VISIBLE else View.GONE
            val em = customer.optString("email").trim()
            emailTv?.text = em
            emailTv?.visibility = if (em.isNotEmpty()) View.VISIBLE else View.GONE

            val viewMap = mapOf(
                "father_name" to fatherTv,
                "mother_name" to motherTv,
                "phone" to phoneTv,
                "dob" to dobTv,
                "email" to emailTv,
            )
            val ordArr = customer.optJSONArray("profile_order")
            if (ordArr != null && ordArr.length() > 0 && frontInfoCol != null) {
                val ordered = mutableListOf<String>()
                for (i in 0 until ordArr.length()) {
                    val k = ordArr.optString(i).trim()
                    if (k in viewMap && k !in ordered) ordered.add(k)
                }
                listOf("father_name", "mother_name", "phone", "dob", "email").forEach { if (it !in ordered) ordered.add(it) }
                frontInfoCol?.apply {
                    viewMap.values.forEach { v -> if (v != null) removeView(v) }
                    ordered.forEach { k -> viewMap[k]?.let { addView(it) } }
                }
            }

            val addr = customer.optString("address").trim().ifEmpty { "Address not added" }
            addrTv?.text = addr
            qrIv?.setImageBitmap(encodeQrBitmap("CDP:$uid:$name:$ph", 220))
        }

        fun flip(direction: Float = 1f) {
            val midAngle = if (direction >= 0f) 90f else -90f
            animate().rotationY(midAngle).setDuration(145).withEndAction {
                flipped = !flipped
                frontFace.visibility = if (flipped) View.GONE else View.VISIBLE
                backFace.visibility = if (flipped) View.VISIBLE else View.GONE
                rotationY = -midAngle
                animate().rotationY(0f).setDuration(155).start()
            }.start()
        }

        override fun onInterceptTouchEvent(ev: MotionEvent): Boolean {
            when (ev.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    downX = ev.x
                    downY = ev.y
                    swiped = false
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = ev.x - downX
                    val dy = ev.y - downY
                    if (abs(dx) > dpf(context, 18f) && abs(dx) > abs(dy) * 1.2f) {
                        swiped = true
                        return true
                    }
                }
            }
            return false
        }

        @SuppressLint("ClickableViewAccessibility")
        override fun onTouchEvent(event: MotionEvent): Boolean {
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    downX = event.x
                    downY = event.y
                    swiped = false
                    parent.requestDisallowInterceptTouchEvent(true)
                    return true
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = event.x - downX
                    val dy = event.y - downY
                    if (abs(dx) > dpf(context, 24f) && abs(dx) > abs(dy) * 1.2f) {
                        swiped = true
                    }
                    rotationY = (dx / width.coerceAtLeast(1)) * 22f
                    return true
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    parent.requestDisallowInterceptTouchEvent(false)
                    val dx = event.x - downX
                    val dy = event.y - downY
                    if (swiped || (abs(dx) > dpf(context, 28f) && abs(dx) > abs(dy) * 1.2f)) {
                        flip(if (dx >= 0f) 1f else -1f)
                    } else {
                        animate().rotationY(0f).setDuration(160).start()
                        if (abs(dx) < dpf(context, 10f) && abs(dy) < dpf(context, 10f) && event.actionMasked == MotionEvent.ACTION_UP) {
                            onCardTap?.invoke()
                        }
                    }
                    return true
                }
            }
            return super.onTouchEvent(event)
        }

        override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
            val w = MeasureSpec.getSize(widthMeasureSpec)
            val h = if (portraitMode) {
                (w * 1.32).toInt().coerceIn(dp(context, 340), (resources.displayMetrics.heightPixels * 0.56f).toInt())
            } else {
                val ratio = 54.0 / 85.6
                (w * ratio).toInt().coerceAtLeast(dp(context, 175))
            }
            super.onMeasure(
                MeasureSpec.makeMeasureSpec(w, MeasureSpec.EXACTLY),
                MeasureSpec.makeMeasureSpec(h, MeasureSpec.EXACTLY),
            )
        }
    }

    // ── Pinch-to-Zoom Image Viewer ────────────────────────────────────────────

    class PinchZoomImageView(ctx: Context) : View(ctx) {
        private var bitmap: Bitmap? = null
        private val mat = Matrix()
        private var curScale = 1f
        private var lastX = 0f
        private var lastY = 0f
        private var activePtr = MotionEvent.INVALID_POINTER_ID

        private val scaleDetector = ScaleGestureDetector(
            ctx,
            object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
                override fun onScale(detector: ScaleGestureDetector): Boolean {
                    val factor = detector.scaleFactor
                    val next = (curScale * factor).coerceIn(0.8f, 6f)
                    val realFactor = next / curScale
                    curScale = next
                    mat.postScale(realFactor, realFactor, detector.focusX, detector.focusY)
                    invalidate()
                    return true
                }
            },
        )

        private val gestureDetector = GestureDetector(
            ctx,
            object : GestureDetector.SimpleOnGestureListener() {
                override fun onDoubleTap(e: MotionEvent): Boolean {
                    if (curScale > 1.3f) {
                        fitToView()
                    } else {
                        curScale = 2.4f
                        mat.postScale(2.4f, 2.4f, e.x, e.y)
                        invalidate()
                    }
                    return true
                }
            },
        )

        fun setBitmap(bmp: Bitmap?) {
            bitmap = bmp
            post { fitToView() }
        }

        private fun fitToView() {
            val b = bitmap ?: return
            if (width <= 0 || height <= 0) return
            mat.reset()
            curScale = 1f
            val sx = width.toFloat() / b.width
            val sy = height.toFloat() / b.height
            val s = min(sx, sy) * 0.96f
            val dx = (width - b.width * s) / 2f
            val dy = (height - b.height * s) / 2f
            mat.postScale(s, s)
            mat.postTranslate(dx, dy)
            invalidate()
        }

        override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
            super.onSizeChanged(w, h, oldw, oldh)
            fitToView()
        }

        @SuppressLint("ClickableViewAccessibility")
        override fun onTouchEvent(event: MotionEvent): Boolean {
            scaleDetector.onTouchEvent(event)
            gestureDetector.onTouchEvent(event)
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    lastX = event.x
                    lastY = event.y
                    activePtr = event.getPointerId(0)
                }
                MotionEvent.ACTION_MOVE -> if (!scaleDetector.isInProgress && event.pointerCount == 1) {
                    val idx = event.findPointerIndex(activePtr)
                    if (idx >= 0) {
                        val dx = event.getX(idx) - lastX
                        val dy = event.getY(idx) - lastY
                        mat.postTranslate(dx, dy)
                        lastX = event.getX(idx)
                        lastY = event.getY(idx)
                        invalidate()
                    }
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> activePtr = MotionEvent.INVALID_POINTER_ID
            }
            return true
        }

        override fun onDraw(canvas: Canvas) {
            bitmap?.let { canvas.drawBitmap(it, mat, Paint(Paint.FILTER_BITMAP_FLAG)) }
        }
    }

    // ── Studio Live Preview + Touch Crop + 4-Corner Perspective Align ────────

    class CropPreviewView(ctx: Context) : View(ctx) {
        enum class EditMode { CROP_RECT, PERSPECTIVE_QUAD }

        var editMode: EditMode = EditMode.CROP_RECT
            set(value) {
                field = value
                invalidate()
            }

        private var baseBmp: Bitmap? = null
        private var srcBmp: Bitmap? = null
        private val imgRect = RectF()
        private var cropL = 0f
        private var cropT = 0f
        private var cropR = 1f
        private var cropB = 1f
        private val quadPts = floatArrayOf(0.06f, 0.06f, 0.94f, 0.06f, 0.94f, 0.94f, 0.06f, 0.94f)
        private var quadDirty = false
        private var activeHandle = -1
        private val opHistory = mutableListOf<JSONObject>()

        var brightness = 1f
        var contrast = 1f
        var saturation = 1f
        var grayscale = false
        var rotateDeg = 0f
            set(value) {
                if (abs(field - value) > 0.05f) {
                    field = value
                    rebuildRotatedPreview()
                }
            }

        private var lastX = 0f
        private var lastY = 0f

        private fun rebuildRotatedPreview() {
            val raw = baseBmp
            if (raw == null) {
                srcBmp = null
                invalidate()
                return
            }
            srcBmp = if (abs(rotateDeg) <= 0.1f) {
                raw
            } else {
                val m = Matrix().apply { postRotate(rotateDeg) }
                Bitmap.createBitmap(raw, 0, 0, raw.width, raw.height, m, true)
            }
            invalidate()
        }

        fun setBitmap(bmp: Bitmap?) {
            baseBmp = bmp
            srcBmp = bmp
            rotateDeg = 0f
            opHistory.clear()
            resetCrop()
        }

        fun resetCrop() {
            cropL = 0f; cropT = 0f; cropR = 1f; cropB = 1f
            quadPts[0] = 0.06f; quadPts[1] = 0.06f
            quadPts[2] = 0.94f; quadPts[3] = 0.06f
            quadPts[4] = 0.94f; quadPts[5] = 0.94f
            quadPts[6] = 0.06f; quadPts[7] = 0.94f
            quadDirty = false
            invalidate()
        }

        fun applyIdAspectCrop() {
            cropL = 0.08f; cropR = 0.92f; cropT = 0.16f; cropB = 0.84f
            editMode = EditMode.CROP_RECT
            invalidate()
        }

        fun hasCustomCrop(): Boolean = cropL > 0.01f || cropT > 0.01f || cropR < 0.99f || cropB < 0.99f
        fun hasCustomQuad(): Boolean = quadDirty

        fun getCropPct(): FloatArray? {
            if (!hasCustomCrop()) return null
            return floatArrayOf(cropL * 100f, cropT * 100f, cropR * 100f, cropB * 100f)
        }

        fun getQuadPct(): List<Pair<Float, Float>>? {
            if (!quadDirty) return null
            return listOf(
                quadPts[0] * 100f to quadPts[1] * 100f,
                quadPts[2] * 100f to quadPts[3] * 100f,
                quadPts[4] * 100f to quadPts[5] * 100f,
                quadPts[6] * 100f to quadPts[7] * 100f,
            )
        }

        fun buildOrderedOps(): JSONArray {
            val arr = JSONArray()
            opHistory.forEach { arr.put(JSONObject(it.toString())) }
            val normRot = ((rotateDeg.roundToInt() % 360) + 360) % 360
            if (normRot != 0) {
                arr.put(JSONObject().put("op", "rotate").put("deg", normRot))
            }
            if (hasCustomCrop()) {
                arr.put(
                    JSONObject().put("op", "crop").put(
                        "crop_pct",
                        JSONArray()
                            .put((cropL * 100f).toDouble())
                            .put((cropT * 100f).toDouble())
                            .put((cropR * 100f).toDouble())
                            .put((cropB * 100f).toDouble()),
                    ),
                )
            }
            return arr
        }

        /** Flattens the preview bitmap immediately using 4-corner perspective warp (Matrix.setPolyToPoly). */
        fun applyPerspectivePreview(): Boolean {
            val normRot = ((rotateDeg.roundToInt() % 360) + 360) % 360
            if (normRot != 0 && srcBmp != null) {
                opHistory.add(JSONObject().put("op", "rotate").put("deg", normRot))
                baseBmp = srcBmp
                rotateDeg = 0f
            }
            val b = srcBmp ?: return false
            val bw = b.width.toFloat()
            val bh = b.height.toFloat()
            val src = floatArrayOf(
                quadPts[0] * bw, quadPts[1] * bh,
                quadPts[2] * bw, quadPts[3] * bh,
                quadPts[4] * bw, quadPts[5] * bh,
                quadPts[6] * bw, quadPts[7] * bh,
            )
            val wTop = hypot(src[2] - src[0], src[3] - src[1])
            val wBot = hypot(src[4] - src[6], src[5] - src[7])
            val hL = hypot(src[6] - src[0], src[7] - src[1])
            val hR = hypot(src[4] - src[2], src[5] - src[3])
            val outW = max(wTop, wBot).roundToInt().coerceIn(64, 2400)
            val outH = max(hL, hR).roundToInt().coerceIn(64, 2400)
            val dst = floatArrayOf(
                0f, 0f,
                outW.toFloat(), 0f,
                outW.toFloat(), outH.toFloat(),
                0f, outH.toFloat(),
            )
            val polyMat = Matrix()
            if (!polyMat.setPolyToPoly(src, 0, dst, 0, 4)) return false
            val qJson = JSONArray()
            for (i in 0..3) {
                qJson.put(
                    JSONArray()
                        .put((quadPts[i * 2] * 100f).toDouble())
                        .put((quadPts[i * 2 + 1] * 100f).toDouble()),
                )
            }
            opHistory.add(JSONObject().put("op", "quad").put("quad_pct", qJson))

            val out = Bitmap.createBitmap(outW, outH, Bitmap.Config.ARGB_8888)
            val c = Canvas(out)
            c.drawBitmap(b, polyMat, Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG))
            baseBmp = out
            srcBmp = out
            cropL = 0f; cropT = 0f; cropR = 1f; cropB = 1f
            quadPts[0] = 0.06f; quadPts[1] = 0.06f
            quadPts[2] = 0.94f; quadPts[3] = 0.06f
            quadPts[4] = 0.94f; quadPts[5] = 0.94f
            quadPts[6] = 0.06f; quadPts[7] = 0.94f
            quadDirty = false
            editMode = EditMode.CROP_RECT
            invalidate()
            return true
        }

        private fun buildColorFilter(): ColorMatrixColorFilter {
            val cm = ColorMatrix()
            if (grayscale) cm.setSaturation(0f) else cm.setSaturation(saturation)
            val c = contrast
            val b = (brightness - 1f) * 255f
            val t = 128f * (1f - c) + b
            val scaleMat = ColorMatrix(
                floatArrayOf(
                    c, 0f, 0f, 0f, t,
                    0f, c, 0f, 0f, t,
                    0f, 0f, c, 0f, t,
                    0f, 0f, 0f, 1f, 0f,
                ),
            )
            cm.postConcat(scaleMat)
            return ColorMatrixColorFilter(cm)
        }

        override fun onDraw(canvas: Canvas) {
            val b = srcBmp ?: return
            val pad = dpf(context, 12f)
            val availW = (width - pad * 2).coerceAtLeast(1f)
            val availH = (height - pad * 2).coerceAtLeast(1f)
            val s = min(availW / b.width, availH / b.height)
            val dw = b.width * s
            val dh = b.height * s
            val left = (width - dw) / 2f
            val top = (height - dh) / 2f
            imgRect.set(left, top, left + dw, top + dh)

            val p = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG).apply {
                colorFilter = buildColorFilter()
            }
            canvas.drawBitmap(b, null, imgRect, p)

            val boxP = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                style = Paint.Style.STROKE
                strokeWidth = dpf(context, 2.8f)
                color = Color.parseColor("#38BDF8")
            }
            val handleP = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#F8FAFC") }
            val hr = dpf(context, 9f)

            if (editMode == EditMode.CROP_RECT) {
                val cl = imgRect.left + cropL * imgRect.width()
                val ct = imgRect.top + cropT * imgRect.height()
                val cr = imgRect.left + cropR * imgRect.width()
                val cb = imgRect.top + cropB * imgRect.height()

                val dimP = Paint().apply { color = Color.argb(128, 2, 6, 23) }
                canvas.drawRect(imgRect.left, imgRect.top, imgRect.right, ct, dimP)
                canvas.drawRect(imgRect.left, cb, imgRect.right, imgRect.bottom, dimP)
                canvas.drawRect(imgRect.left, ct, cl, cb, dimP)
                canvas.drawRect(cr, ct, imgRect.right, cb, dimP)
                canvas.drawRect(cl, ct, cr, cb, boxP)

                for ((hx, hy) in listOf(cl to ct, cr to ct, cl to cb, cr to cb)) {
                    canvas.drawCircle(hx, hy, hr, handleP)
                    canvas.drawCircle(hx, hy, hr, boxP)
                }
            } else {
                val px = FloatArray(8)
                for (i in 0..3) {
                    px[i * 2] = imgRect.left + quadPts[i * 2] * imgRect.width()
                    px[i * 2 + 1] = imgRect.top + quadPts[i * 2 + 1] * imgRect.height()
                }
                val poly = Path().apply {
                    moveTo(px[0], px[1])
                    lineTo(px[2], px[3])
                    lineTo(px[4], px[5])
                    lineTo(px[6], px[7])
                    close()
                }
                canvas.drawPath(
                    poly,
                    Paint(Paint.ANTI_ALIAS_FLAG).apply {
                        style = Paint.Style.FILL
                        color = Color.argb(46, 56, 189, 248)
                    },
                )
                canvas.drawPath(poly, boxP)
                for (i in 0..3) {
                    canvas.drawCircle(px[i * 2], px[i * 2 + 1], hr * 1.15f, handleP)
                    canvas.drawCircle(px[i * 2], px[i * 2 + 1], hr * 1.15f, boxP)
                }
            }
        }

        @SuppressLint("ClickableViewAccessibility")
        override fun onTouchEvent(event: MotionEvent): Boolean {
            if (imgRect.width() <= 1f || imgRect.height() <= 1f) return false
            val hitR = dpf(context, 34f)

            if (editMode == EditMode.PERSPECTIVE_QUAD) {
                when (event.actionMasked) {
                    MotionEvent.ACTION_DOWN -> {
                        parent.requestDisallowInterceptTouchEvent(true)
                        var best = -1
                        var bestD = hitR
                        for (i in 0..3) {
                            val hx = imgRect.left + quadPts[i * 2] * imgRect.width()
                            val hy = imgRect.top + quadPts[i * 2 + 1] * imgRect.height()
                            val dist = hypot(event.x - hx, event.y - hy)
                            if (dist < bestD) {
                                bestD = dist
                                best = i
                            }
                        }
                        activeHandle = best
                        return activeHandle >= 0
                    }
                    MotionEvent.ACTION_MOVE -> {
                        if (activeHandle !in 0..3) return false
                        quadPts[activeHandle * 2] = ((event.x - imgRect.left) / imgRect.width()).coerceIn(0f, 1f)
                        quadPts[activeHandle * 2 + 1] = ((event.y - imgRect.top) / imgRect.height()).coerceIn(0f, 1f)
                        quadDirty = true
                        invalidate()
                        return true
                    }
                    MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                        parent.requestDisallowInterceptTouchEvent(false)
                        activeHandle = -1
                    }
                }
                return super.onTouchEvent(event)
            }

            val cl = imgRect.left + cropL * imgRect.width()
            val ct = imgRect.top + cropT * imgRect.height()
            val cr = imgRect.left + cropR * imgRect.width()
            val cb = imgRect.top + cropB * imgRect.height()
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    parent.requestDisallowInterceptTouchEvent(true)
                    lastX = event.x; lastY = event.y
                    activeHandle = when {
                        hypot(event.x - cl, event.y - ct) < hitR -> 0
                        hypot(event.x - cr, event.y - ct) < hitR -> 1
                        hypot(event.x - cl, event.y - cb) < hitR -> 2
                        hypot(event.x - cr, event.y - cb) < hitR -> 3
                        event.x in cl..cr && event.y in ct..cb -> 4
                        else -> -1
                    }
                    return activeHandle >= 0
                }
                MotionEvent.ACTION_MOVE -> {
                    if (activeHandle < 0) return false
                    val dx = (event.x - lastX) / imgRect.width()
                    val dy = (event.y - lastY) / imgRect.height()
                    lastX = event.x; lastY = event.y
                    val minGap = 0.08f
                    when (activeHandle) {
                        0 -> { cropL = (cropL + dx).coerceIn(0f, cropR - minGap); cropT = (cropT + dy).coerceIn(0f, cropB - minGap) }
                        1 -> { cropR = (cropR + dx).coerceIn(cropL + minGap, 1f); cropT = (cropT + dy).coerceIn(0f, cropB - minGap) }
                        2 -> { cropL = (cropL + dx).coerceIn(0f, cropR - minGap); cropB = (cropB + dy).coerceIn(cropT + minGap, 1f) }
                        3 -> { cropR = (cropR + dx).coerceIn(cropL + minGap, 1f); cropB = (cropB + dy).coerceIn(cropT + minGap, 1f) }
                        4 -> {
                            val w = cropR - cropL; val h = cropB - cropT
                            val nl = (cropL + dx).coerceIn(0f, 1f - w)
                            val nt = (cropT + dy).coerceIn(0f, 1f - h)
                            cropL = nl; cropR = nl + w; cropT = nt; cropB = nt + h
                        }
                    }
                    invalidate()
                    return true
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    parent.requestDisallowInterceptTouchEvent(false)
                    activeHandle = -1
                }
            }
            return super.onTouchEvent(event)
        }
    }

    /** Compact circular donut percentage ring (0%-100%) for upload & download progress. */
    class CircularProgressRingView(
        ctx: Context,
        private val sizeDp: Int = 34,
    ) : View(ctx) {
        var palette: Palette = currentPalette
            set(value) {
                field = value
                invalidate()
            }
        var progressPct: Int = 0
            set(value) {
                field = value.coerceIn(0, 100)
                invalidate()
            }

        private val arcRect = RectF()
        private val trackPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
        private val progPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeCap = Paint.Cap.ROUND
        }
        private val txtPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            textAlign = Paint.Align.CENTER
            typeface = Typeface.DEFAULT_BOLD
        }

        override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
            val px = dp(context, sizeDp)
            setMeasuredDimension(px, px)
        }

        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            val p = palette
            val stroke = max(dpf(context, 3f), width * 0.11f)
            val pad = stroke / 2f + dpf(context, 1.5f)
            arcRect.set(pad, pad, width - pad, height - pad)

            trackPaint.strokeWidth = stroke
            trackPaint.color = if (p.dark) Color.argb(65, 148, 163, 184) else Color.argb(55, 100, 116, 139)
            canvas.drawOval(arcRect, trackPaint)

            if (progressPct > 0) {
                progPaint.strokeWidth = stroke
                progPaint.color = if (progressPct >= 100) p.emerald else p.cyan
                canvas.drawArc(arcRect, -90f, 360f * (progressPct / 100f), false, progPaint)
            }

            txtPaint.color = if (p.dark) Color.WHITE else p.text
            txtPaint.textSize = width * 0.27f
            val fm = txtPaint.fontMetrics
            val baseline = height / 2f - (fm.ascent + fm.descent) / 2f
            canvas.drawText("$progressPct%", width / 2f, baseline, txtPaint)
        }
    }
}
