package com.customerdesk.pro

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.SweepGradient
import android.graphics.drawable.GradientDrawable
import android.view.Gravity
import android.view.View
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import com.google.android.material.button.MaterialButton

object UiKit {
    val BG = Color.parseColor("#070B14")
    val CARD = Color.parseColor("#111A2E")
    val BORDER = Color.parseColor("#263B63")
    val CYAN = Color.parseColor("#38BDF8")
    val INDIGO = Color.parseColor("#6366F1")
    val EMERALD = Color.parseColor("#10B981")
    val AMBER = Color.parseColor("#F59E0B")
    val ROSE = Color.parseColor("#FB7185")
    val TEXT = Color.parseColor("#F1F5F9")
    val MUTED = Color.parseColor("#94A3B8")

    fun dp(ctx: Context, v: Int): Int = (v * ctx.resources.displayMetrics.density).toInt()

    fun cardBg(strokeColor: Int = BORDER, fillColor: Int = CARD, radiusDp: Int = 14, strokeDp: Int = 1, ctx: Context): GradientDrawable =
        GradientDrawable().apply {
            setColor(fillColor)
            cornerRadius = dp(ctx, radiusDp).toFloat()
            setStroke(dp(ctx, strokeDp), strokeColor)
        }

    fun makeCircleAvatar(ctx: Context, name: String, sizeDp: Int = 92): Bitmap {
        val px = dp(ctx, sizeDp)
        val bmp = Bitmap.createBitmap(px, px, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bmp)
        val cx = px / 2f
        val cy = px / 2f
        val ringW = dp(ctx, 4).toFloat()

        val bgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#1E3A8A") }
        canvas.drawCircle(cx, cy, cx - ringW, bgPaint)

        val ringPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = ringW
            shader = SweepGradient(cx, cy, intArrayOf(CYAN, INDIGO, EMERALD, CYAN), null)
        }
        canvas.drawCircle(cx, cy, cx - ringW / 2f, ringPaint)

        val initials = name.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }.take(2).joinToString("") {
            it.first().uppercaseChar().toString()
        }.ifEmpty { "CU" }
        val txtPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.WHITE
            textSize = px * 0.34f
            isFakeBoldText = true
            textAlign = Paint.Align.CENTER
        }
        val yOff = cy - (txtPaint.descent() + txtPaint.ascent()) / 2f
        canvas.drawText(initials, cx, yOff, txtPaint)
        return bmp
    }

    fun pillButton(ctx: Context, text: String, fillColor: Int = INDIGO): MaterialButton =
        MaterialButton(ctx).apply {
            this.text = text
            isAllCaps = false
            setTextColor(Color.WHITE)
            cornerRadius = dp(ctx, 10)
            setBackgroundColor(fillColor)
            textSize = 13f
            setPadding(dp(ctx, 12), dp(ctx, 8), dp(ctx, 12), dp(ctx, 8))
        }

    fun kpiCard(ctx: Context, title: String, value: String, accent: Int): LinearLayout =
        LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            background = cardBg(accent, CARD, 12, 1, ctx)
            setPadding(dp(ctx, 12), dp(ctx, 10), dp(ctx, 12), dp(ctx, 10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(dp(ctx, 4), dp(ctx, 4), dp(ctx, 4), dp(ctx, 4))
            }
            addView(TextView(ctx).apply { text = title; setTextColor(MUTED); textSize = 11f })
            addView(TextView(ctx).apply { text = value; setTextColor(TEXT); textSize = 18f; setTypeface(null, android.graphics.Typeface.BOLD) })
        }

    fun copyText(ctx: Context, label: String, value: String) {
        val cm = ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText(label, value))
        Toast.makeText(ctx, "Copied $label", Toast.LENGTH_SHORT).show()
    }

    fun headerBar(ctx: Context, title: String, onBack: () -> Unit): LinearLayout =
        LinearLayout(ctx).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(ctx, 12), dp(ctx, 10), dp(ctx, 12), dp(ctx, 10))
            setBackgroundColor(Color.parseColor("#0F172A"))
            addView(pillButton(ctx, "←", Color.parseColor("#1E293B")).apply {
                layoutParams = LinearLayout.LayoutParams(dp(ctx, 48), LinearLayout.LayoutParams.WRAP_CONTENT)
                setOnClickListener { onBack() }
            })
            addView(TextView(ctx).apply {
                text = title
                setTextColor(CYAN)
                textSize = 16f
                setTypeface(null, android.graphics.Typeface.BOLD)
                setPadding(dp(ctx, 12), 0, 0, 0)
            })
        }

    fun divider(ctx: Context): View = View(ctx).apply {
        setBackgroundColor(BORDER)
        layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(ctx, 1))
    }
}
