package com.customerdesk.pro

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.LinearGradient
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.text.InputType
import android.text.TextUtils
import android.util.Base64
import android.view.GestureDetector
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import android.view.ViewGroup
import android.view.animation.OvershootInterpolator
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.content.res.ResourcesCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import com.google.android.material.bottomnavigation.BottomNavigationView
import com.google.android.material.button.MaterialButton
import com.google.android.material.card.MaterialCardView
import com.google.android.material.navigation.NavigationBarView
import com.google.android.material.textfield.TextInputEditText
import com.google.android.material.textfield.TextInputLayout
import com.google.zxing.BarcodeFormat
import com.google.zxing.qrcode.QRCodeWriter
import eightbitlab.com.blurview.BlurTarget
import eightbitlab.com.blurview.BlurView
import org.json.JSONObject
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

/**
 * Customer Desk Pro — Stylish Material 3 UI Kit + Custom Interactive Views.
 * Includes interactive 3D CR80 ID Card canvas (tilt, flip, photo, PNG export),
 * Pinch-to-Zoom Document Viewer, and Touch Crop + Live Studio Preview Canvas.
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

    fun palette(dark: Boolean): Palette = paletteByName(if (dark) "midnight" else "daylight")

    fun paletteByName(name: String): Palette = when (name.lowercase()) {
        "ocean" -> Palette(
            dark = true,
            bg = Color.parseColor("#041320"),
            card = Color.parseColor("#BF08263D"),
            cardAlt = Color.parseColor("#D90C3B5E"),
            border = Color.parseColor("#5938BDF8"),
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
            card = Color.parseColor("#B807241E"),
            cardAlt = Color.parseColor("#CC0B342C"),
            border = Color.parseColor("#4DA7F3D0"),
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
            card = Color.parseColor("#BA1A0F34"),
            cardAlt = Color.parseColor("#CC26164A"),
            border = Color.parseColor("#4DE9D5FF"),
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
            card = Color.parseColor("#CCFFFFFF"),
            cardAlt = Color.parseColor("#E6F1F6FD"),
            border = Color.parseColor("#2E0F172A"),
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
            card = Color.parseColor("#BA0F172A"),
            cardAlt = Color.parseColor("#CC141F38"),
            border = Color.parseColor("#38E2E8F0"),
            cyan = Color.parseColor("#38BDF8"),
            indigo = Color.parseColor("#818CF8"),
            emerald = Color.parseColor("#34D399"),
            amber = Color.parseColor("#FBBF24"),
            rose = Color.parseColor("#FB7185"),
            text = Color.parseColor("#F8FAFC"),
            muted = Color.parseColor("#94A3B8"),
        )
    }

    fun fontRegular(ctx: Context): Typeface =
        ResourcesCompat.getFont(ctx, R.font.jakarta_regular) ?: Typeface.DEFAULT

    fun fontSemiBold(ctx: Context): Typeface =
        ResourcesCompat.getFont(ctx, R.font.jakarta_semibold) ?: Typeface.DEFAULT_BOLD

    fun fontBold(ctx: Context): Typeface =
        ResourcesCompat.getFont(ctx, R.font.jakarta_bold) ?: Typeface.DEFAULT_BOLD

    fun fontMono(ctx: Context): Typeface =
        ResourcesCompat.getFont(ctx, R.font.jetbrains_mono_bold) ?: Typeface.MONOSPACE

    fun auroraBackground(p: Palette): GradientDrawable = GradientDrawable(
        GradientDrawable.Orientation.TL_BR,
        intArrayOf(
            Color.argb(255, (Color.red(p.bg) + 12).coerceAtMost(255), (Color.green(p.bg) + 20).coerceAtMost(255), (Color.blue(p.bg) + 36).coerceAtMost(255)),
            p.bg,
            Color.argb(255, (Color.red(p.bg) + 6).coerceAtMost(255), (Color.green(p.bg) + 12).coerceAtMost(255), (Color.blue(p.bg) + 24).coerceAtMost(255)),
        ),
    )

    fun frostedBlurBar(ctx: Context, p: Palette, target: BlurTarget, blurRadius: Float = 22f): BlurView =
        BlurView(ctx).apply {
            val overlay = if (p.dark) Color.argb(145, Color.red(p.bg), Color.green(p.bg), Color.blue(p.bg))
            else Color.argb(165, 255, 255, 255)
            setupWith(target)
                .setFrameClearDrawable(auroraBackground(p))
                .setBlurRadius(blurRadius)
                .setOverlayColor(overlay)
        }

    @SuppressLint("ClickableViewAccessibility")
    fun attachSpringTouch(v: View) {
        v.setOnTouchListener { target, ev ->
            when (ev.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    target.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                    target.animate().scaleX(0.955f).scaleY(0.955f).setDuration(90).start()
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    target.animate()
                        .scaleX(1f)
                        .scaleY(1f)
                        .setDuration(190)
                        .setInterpolator(OvershootInterpolator(1.6f))
                        .start()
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
            cardElevation = dpf(ctx, 2f)
        }

    fun pillBtn(
        ctx: Context,
        label: String,
        bgColor: Int,
        fgColor: Int = Color.WHITE,
        compact: Boolean = false,
    ): MaterialButton = MaterialButton(ctx).apply {
        text = label
        isAllCaps = false
        setTextColor(fgColor)
        backgroundTintList = ColorStateList.valueOf(bgColor)
        cornerRadius = dp(ctx, if (compact) 10 else 14)
        textSize = if (compact) 12.5f else 14f
        typeface = fontBold(ctx)
        minWidth = 0
        minimumWidth = 0
        minHeight = dp(ctx, if (compact) 38 else 46)
        minimumHeight = dp(ctx, if (compact) 38 else 46)
        insetTop = 0
        insetBottom = 0
        maxLines = 1
        ellipsize = TextUtils.TruncateAt.END
        setPadding(dp(ctx, if (compact) 10 else 16), dp(ctx, 6), dp(ctx, if (compact) 10 else 16), dp(ctx, 6))
        attachSpringTouch(this)
    }

    fun iconSquareBtn(
        ctx: Context,
        resId: Int,
        bgColor: Int,
        tintColor: Int,
        sizeDp: Int = 38,
    ): ImageView = ImageView(ctx).apply {
        val sz = dp(ctx, sizeDp)
        val pad = dp(ctx, 9)
        setImageResource(resId)
        setColorFilter(tintColor)
        scaleType = ImageView.ScaleType.FIT_CENTER
        background = roundedBg(bgColor, Color.TRANSPARENT, 11, 0, ctx)
        setPadding(pad, pad, pad, pad)
        isClickable = true
        isFocusable = true
        layoutParams = LinearLayout.LayoutParams(sz, sz)
        attachSpringTouch(this)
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
                strokeWidth = dpf(ctx, 1.5f)
                color = accent
            }
            c.drawCircle(cx, cy, cx - dpf(ctx, 1f), strokeP)
            if (decoded != null) {
                val path = android.graphics.Path().apply { addCircle(cx, cy, cx - dpf(ctx, 2f), android.graphics.Path.Direction.CW) }
                c.save()
                c.clipPath(path)
                c.drawBitmap(decoded, null, RectF(0f, 0f, sz.toFloat(), sz.toFloat()), null)
                c.restore()
            } else {
                val initials = name.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }.take(2)
                    .joinToString("") { it.first().uppercaseChar().toString() }.ifEmpty { "CU" }
                val tp = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                    color = accent
                    textSize = sz * 0.36f
                    isFakeBoldText = true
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
        activity.window.statusBarColor = p.card
        activity.window.navigationBarColor = p.card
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
        setBackgroundColor(p.card)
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
            Color.argb(40, Color.red(p.cyan), Color.green(p.cyan), Color.blue(p.cyan)),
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
                tv.setPadding(dp(ctx, 10), dp(ctx, 10), dp(ctx, 10), dp(ctx, 10))
                return tv
            }

            override fun getDropDownView(position: Int, convertView: View?, parent: ViewGroup): View {
                val tv = (super.getDropDownView(position, convertView, parent) as TextView)
                tv.setBackgroundColor(p.card)
                tv.setTextColor(p.text)
                tv.textSize = 14f
                tv.setPadding(dp(ctx, 14), dp(ctx, 12), dp(ctx, 14), dp(ctx, 12))
                return tv
            }
        }.apply {
            setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
        }

    fun badge(ctx: Context, label: String, accent: Int, p: Palette): TextView = TextView(ctx).apply {
        text = label
        textSize = 11f
        typeface = Typeface.DEFAULT_BOLD
        setTextColor(accent)
        background = roundedBg(Color.argb(36, Color.red(accent), Color.green(accent), Color.blue(accent)), accent, 20, 1, ctx)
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
            setBoxCornerRadii(dpf(ctx, 12f), dpf(ctx, 12f), dpf(ctx, 12f), dpf(ctx, 12f))
            boxStrokeColor = p.cyan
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
            background = roundedBg(p.card, accent, 14, 1, ctx)
            setPadding(dp(ctx, 12), dp(ctx, 10), dp(ctx, 12), dp(ctx, 10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(dp(ctx, 4), dp(ctx, 4), dp(ctx, 4), dp(ctx, 4))
            }
            addView(TextView(ctx).apply {
                text = title
                textSize = 11.5f
                setTextColor(p.muted)
            })
            addView(TextView(ctx).apply {
                text = value
                textSize = 17f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(accent)
                setPadding(0, dp(ctx, 2), 0, 0)
            })
        }

    // ── Interactive 3D ISO CR80 ID Card Canvas ────────────────────────────────

    class Cr80IdCardView(ctx: Context) : View(ctx) {
        var customer: JSONObject = JSONObject()
            set(value) {
                field = value
                photoBmp = decodeDataUrlBitmap(value.optString("photo_base64"))
                qrBmp = encodeQrBitmap("CDP:${value.optString("user_id")}:${value.optString("full_name")}", 190)
                invalidate()
            }
        var flipped = false
            private set
        private var photoBmp: Bitmap? = null
        private var qrBmp: Bitmap? = null
        private var sheenRatio = 0.35f

        init {
            cameraDistance = 9000f * resources.displayMetrics.density
        }

        fun flip() {
            animate().rotationY(90f).setDuration(140).withEndAction {
                flipped = !flipped
                rotationY = -90f
                invalidate()
                animate().rotationY(0f).setDuration(140).start()
            }.start()
        }

        @SuppressLint("ClickableViewAccessibility")
        override fun onTouchEvent(event: MotionEvent): Boolean {
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN, MotionEvent.ACTION_MOVE -> {
                    val nx = (event.x / width.coerceAtLeast(1) - 0.5f) * 14f
                    val ny = (event.y / height.coerceAtLeast(1) - 0.5f) * -10f
                    rotationY = nx
                    rotationX = ny
                    sheenRatio = (event.x / width.coerceAtLeast(1)).coerceIn(0f, 1f)
                    invalidate()
                    return true
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    animate().rotationX(0f).rotationY(0f).setDuration(220).start()
                }
            }
            return super.onTouchEvent(event)
        }

        override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
            val w = MeasureSpec.getSize(widthMeasureSpec)
            val h = (w * (54.0 / 85.6)).toInt()
            setMeasuredDimension(w, h)
        }

        override fun onDraw(canvas: Canvas) {
            drawCard(canvas, width.toFloat(), height.toFloat(), flipped)
        }

        fun exportHighResPng(): Bitmap {
            val out = Bitmap.createBitmap(1012, 638, Bitmap.Config.ARGB_8888)
            drawCard(Canvas(out), 1012f, 638f, isBack = false)
            return out
        }

        private fun drawCard(canvas: Canvas, w: Float, h: Float, isBack: Boolean) {
            val pad = w * 0.02f
            val r = w * 0.045f
            val cardRect = RectF(pad, pad, w - pad, h - pad)

            val bgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                shader = LinearGradient(
                    0f, 0f, w, h,
                    intArrayOf(
                        Color.parseColor("#08142B"),
                        Color.parseColor("#132046"),
                        Color.parseColor("#07152D"),
                    ),
                    null,
                    Shader.TileMode.CLAMP,
                )
            }
            canvas.drawRoundRect(cardRect, r, r, bgPaint)

            // Vector guilloché security waves
            val waveP = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                style = Paint.Style.STROKE
                strokeWidth = w * 0.0022f
                color = Color.argb(42, 125, 211, 252)
            }
            for (i in 0..6) {
                val path = android.graphics.Path()
                val wy = h * (0.14f + i * 0.13f)
                path.moveTo(pad, wy)
                path.quadTo(w * 0.5f, wy - h * 0.09f, w - pad, wy)
                canvas.drawPath(path, waveP)
            }

            // Holographic sheen
            val sx = sheenRatio * w
            val sheenPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                shader = LinearGradient(
                    sx - w * 0.25f, 0f, sx + w * 0.25f, h,
                    intArrayOf(Color.TRANSPARENT, Color.argb(56, 56, 189, 248), Color.TRANSPARENT),
                    null,
                    Shader.TileMode.CLAMP,
                )
            }
            canvas.drawRoundRect(cardRect, r, r, sheenPaint)

            val borderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                style = Paint.Style.STROKE
                strokeWidth = w * 0.005f
                color = Color.argb(120, 224, 242, 254)
            }
            canvas.drawRoundRect(cardRect, r, r, borderPaint)

            val titleP = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                color = Color.parseColor("#7DD3FC")
                textSize = w * 0.030f
                letterSpacing = 0.10f
                typeface = fontBold(context)
            }
            val bodyP = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                color = Color.WHITE
                textSize = w * 0.049f
                typeface = fontBold(context)
            }
            val subP = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                color = Color.parseColor("#CBD5E1")
                textSize = w * 0.027f
                typeface = fontSemiBold(context)
            }

            if (!isBack) {
                canvas.drawText("CUSTOMER DESK PRO", w * 0.06f, h * 0.14f, titleP)
                val tier = customer.optString("tier", "VERIFIED MEMBER").ifBlank { "VERIFIED MEMBER" }
                val tierP = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                    color = Color.parseColor("#FDE68A")
                    textSize = w * 0.024f
                    isFakeBoldText = true
                    textAlign = Paint.Align.RIGHT
                }
                canvas.drawText(tier, w * 0.94f, h * 0.14f, tierP)

                // EMV Chip
                val chipRect = RectF(w * 0.06f, h * 0.21f, w * 0.17f, h * 0.36f)
                val chipPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                    shader = LinearGradient(
                        chipRect.left, chipRect.top, chipRect.right, chipRect.bottom,
                        Color.parseColor("#FBBF24"), Color.parseColor("#B45309"),
                        Shader.TileMode.CLAMP,
                    )
                }
                canvas.drawRoundRect(chipRect, w * 0.015f, w * 0.015f, chipPaint)

                // Portrait box
                val pRect = RectF(w * 0.72f, h * 0.24f, w * 0.92f, h * 0.63f)
                val pBg = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#1E293B") }
                canvas.drawRoundRect(pRect, w * 0.02f, w * 0.02f, pBg)
                val bmp = photoBmp
                if (bmp != null) {
                    canvas.save()
                    canvas.clipRect(pRect)
                    canvas.drawBitmap(bmp, null, pRect, null)
                    canvas.restore()
                } else {
                    val ini = customer.optString("full_name", "CD")
                        .split(Regex("\\s+")).filter { it.isNotEmpty() }.take(2)
                        .joinToString("") { it.first().uppercaseChar().toString() }.ifEmpty { "CD" }
                    val iniP = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                        color = Color.parseColor("#7DD3FC")
                        textSize = w * 0.07f
                        isFakeBoldText = true
                        textAlign = Paint.Align.CENTER
                    }
                    canvas.drawText(ini, pRect.centerX(), pRect.centerY() + w * 0.025f, iniP)
                }
                canvas.drawRoundRect(pRect, w * 0.02f, w * 0.02f, borderPaint)

                canvas.drawText(customer.optString("full_name", "Customer"), w * 0.06f, h * 0.50f, bodyP)
                val idP = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                    color = Color.parseColor("#7DD3FC")
                    textSize = w * 0.036f
                    typeface = fontMono(context)
                }
                canvas.drawText(customer.optString("user_id", "CUST-ID"), w * 0.06f, h * 0.60f, idP)
                canvas.drawText(customer.optString("phone", "").ifBlank { "No Phone" }, w * 0.06f, h * 0.72f, subP)
                canvas.drawText("DOB: ${customer.optString("dob", "—").ifBlank { "—" }}", w * 0.06f, h * 0.81f, subP)
                val blood = customer.optString("blood_group", "O+").ifBlank { "O+" }
                val since = customer.optString("created_at", "2026").take(4)
                canvas.drawText("Blood: $blood   •   Since: $since", w * 0.06f, h * 0.91f, subP)
            } else {
                // Back side: Magstripe + Real Scannable QR Code + Details
                val stripe = Paint().apply { color = Color.parseColor("#020617") }
                canvas.drawRect(pad, h * 0.12f, w - pad, h * 0.27f, stripe)
                canvas.drawText("AES-256-GCM VERIFIED IDENTITY", w * 0.06f, h * 0.39f, titleP)
                val uid = customer.optString("user_id", "")
                canvas.drawText("ID: $uid", w * 0.06f, h * 0.51f, subP)
                canvas.drawText("DOB: ${customer.optString("dob", "—").ifBlank { "—" }}", w * 0.06f, h * 0.62f, subP)
                canvas.drawText("Email: ${customer.optString("email", "—").ifBlank { "—" }}", w * 0.06f, h * 0.73f, subP)
                canvas.drawText("Addr: ${customer.optString("address", "—").ifBlank { "—" }}", w * 0.06f, h * 0.84f, subP)
                qrBmp?.let { qb ->
                    val qrSize = h * 0.44f
                    val qLeft = w * 0.94f - qrSize
                    val qTop = h * 0.42f
                    val qBg = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE }
                    canvas.drawRoundRect(
                        RectF(qLeft - w * 0.014f, qTop - w * 0.014f, qLeft + qrSize + w * 0.014f, qTop + qrSize + w * 0.014f),
                        w * 0.02f, w * 0.02f, qBg,
                    )
                    canvas.drawBitmap(qb, null, RectF(qLeft, qTop, qLeft + qrSize, qTop + qrSize), null)
                }
            }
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

    // ── Studio Live Preview + Interactive Touch Crop Box ─────────────────────

    class CropPreviewView(ctx: Context) : View(ctx) {
        private var srcBmp: Bitmap? = null
        private val imgRect = RectF()
        private var cropL = 0f
        private var cropT = 0f
        private var cropR = 1f
        private var cropB = 1f
        private var activeHandle = -1 // 0:TL 1:TR 2:BL 3:BR 4:MOVE

        var brightness = 1f
        var contrast = 1f
        var saturation = 1f
        var grayscale = false
        var rotateDeg = 0f

        private var lastX = 0f
        private var lastY = 0f

        fun setBitmap(bmp: Bitmap?) {
            srcBmp = bmp
            resetCrop()
        }

        fun resetCrop() {
            cropL = 0f; cropT = 0f; cropR = 1f; cropB = 1f
            invalidate()
        }

        fun applyIdAspectCrop() {
            // Centered 1.586:1 CR80 ratio
            cropL = 0.08f; cropR = 0.92f; cropT = 0.16f; cropB = 0.84f
            invalidate()
        }

        fun hasCustomCrop(): Boolean = cropL > 0.01f || cropT > 0.01f || cropR < 0.99f || cropB < 0.99f

        /** Returns 0..100 percentages [left, top, right, bottom] matching portal/doc_processor.py. */
        fun getCropPct(): FloatArray? {
            if (!hasCustomCrop()) return null
            return floatArrayOf(cropL * 100f, cropT * 100f, cropR * 100f, cropB * 100f)
        }

        private fun buildColorFilter(): ColorMatrixColorFilter {
            val cm = ColorMatrix()
            if (grayscale) {
                cm.setSaturation(0f)
            } else {
                cm.setSaturation(saturation)
            }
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
            canvas.save()
            if (abs(rotateDeg) > 0.1f) {
                canvas.rotate(rotateDeg, imgRect.centerX(), imgRect.centerY())
            }
            canvas.drawBitmap(b, null, imgRect, p)
            canvas.restore()

            val cl = imgRect.left + cropL * imgRect.width()
            val ct = imgRect.top + cropT * imgRect.height()
            val cr = imgRect.left + cropR * imgRect.width()
            val cb = imgRect.top + cropB * imgRect.height()

            // Darken exterior crop region
            val dimP = Paint().apply { color = Color.argb(130, 2, 6, 23) }
            canvas.drawRect(imgRect.left, imgRect.top, imgRect.right, ct, dimP)
            canvas.drawRect(imgRect.left, cb, imgRect.right, imgRect.bottom, dimP)
            canvas.drawRect(imgRect.left, ct, cl, cb, dimP)
            canvas.drawRect(cr, ct, imgRect.right, cb, dimP)

            val boxP = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                style = Paint.Style.STROKE
                strokeWidth = dpf(context, 3f)
                color = Color.parseColor("#38BDF8")
            }
            canvas.drawRect(cl, ct, cr, cb, boxP)

            val handleP = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#F8FAFC") }
            val hr = dpf(context, 9f)
            for ((hx, hy) in listOf(cl to ct, cr to ct, cl to cb, cr to cb)) {
                canvas.drawCircle(hx, hy, hr, handleP)
                canvas.drawCircle(hx, hy, hr, boxP)
            }
        }

        @SuppressLint("ClickableViewAccessibility")
        override fun onTouchEvent(event: MotionEvent): Boolean {
            if (imgRect.width() <= 1f || imgRect.height() <= 1f) return false
            val cl = imgRect.left + cropL * imgRect.width()
            val ct = imgRect.top + cropT * imgRect.height()
            val cr = imgRect.left + cropR * imgRect.width()
            val cb = imgRect.top + cropB * imgRect.height()
            val hitR = dpf(context, 32f)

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
}
