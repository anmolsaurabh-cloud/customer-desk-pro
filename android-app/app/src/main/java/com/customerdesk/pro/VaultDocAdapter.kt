package com.customerdesk.pro

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.text.TextUtils
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import org.json.JSONObject

/**
 * Modular Document Gallery Adapter (Grid / Tile / List + Long-Press Multi-Select + 3-Dots Menu)
 * Modeled after FossifyOrg & MaterialFiles patterns.
 */
class VaultDocAdapter(
    private val context: Context,
    private val cache: LocalVaultCache,
    private val paletteProvider: () -> UiKit.Palette,
    private val onTap: (JSONObject) -> Unit,
    private val onMenu: (View, JSONObject) -> Unit,
    private val onSelectionChanged: (Set<String>) -> Unit,
) : RecyclerView.Adapter<VaultDocAdapter.Holder>() {

    enum class ViewMode { GRID, TILE, LIST }

    private var items: List<JSONObject> = emptyList()
    var viewMode: ViewMode = ViewMode.GRID
        private set
    val selectedUids: LinkedHashSet<String> = linkedSetOf()

    val isMultiSelect: Boolean
        get() = selectedUids.isNotEmpty()

    class Holder(val root: FrameLayout) : RecyclerView.ViewHolder(root)

    fun submitList(newItems: List<JSONObject>, mode: ViewMode) {
        items = newItems
        viewMode = mode
        val valid = newItems.map { it.optString("doc_uid") }.toSet()
        if (selectedUids.retainAll(valid)) {
            onSelectionChanged(selectedUids.toSet())
        }
        notifyDataSetChanged()
    }

    fun selectAll() {
        items.forEach { it.optString("doc_uid").takeIf(String::isNotBlank)?.let(selectedUids::add) }
        onSelectionChanged(selectedUids.toSet())
        notifyDataSetChanged()
    }

    fun clearSelection() {
        if (selectedUids.isEmpty()) return
        selectedUids.clear()
        onSelectionChanged(emptySet())
        notifyDataSetChanged()
    }

    fun toggleSelect(uid: String) {
        if (uid.isBlank()) return
        if (!selectedUids.add(uid)) selectedUids.remove(uid)
        onSelectionChanged(selectedUids.toSet())
        notifyDataSetChanged()
    }

    fun selectedDocs(): List<JSONObject> = items.filter { selectedUids.contains(it.optString("doc_uid")) }

    override fun getItemCount(): Int = items.size

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): Holder {
        val d = { v: Int -> UiKit.dp(context, v) }
        val box = FrameLayout(context).apply {
            layoutParams = RecyclerView.LayoutParams(
                RecyclerView.LayoutParams.MATCH_PARENT,
                RecyclerView.LayoutParams.WRAP_CONTENT,
            ).apply {
                setMargins(d(4), d(4), d(4), d(4))
            }
        }
        return Holder(box)
    }

    override fun onBindViewHolder(holder: Holder, position: Int) {
        val doc = items[position]
        val p = paletteProvider()
        val d = { v: Int -> UiKit.dp(context, v) }
        val uid = doc.optString("doc_uid")
        val title = doc.optString("title", uid)
        val ext = doc.optString("ext", "").uppercase()
        val cat = doc.optString("category", "General")
        val sub = doc.optString("sub_category")
        val kb = (doc.optInt("size_bytes", 0) / 1024).coerceAtLeast(1)
        val isSelected = selectedUids.contains(uid)
        val cached = cache.hasDocCached(uid)

        val root = holder.root
        root.removeAllViews()

        val card = UiKit.card(context, p, 16).apply {
            if (isSelected) {
                strokeColor = p.cyan
                strokeWidth = d(2)
                setCardBackgroundColor(Color.argb(46, Color.red(p.cyan), Color.green(p.cyan), Color.blue(p.cyan)))
            }
        }
        UiKit.attachSpringTouch(card)

        card.setOnClickListener {
            if (isMultiSelect) toggleSelect(uid) else onTap(doc)
        }
        card.setOnLongClickListener {
            it.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
            toggleSelect(uid)
            true
        }

        val thumbBmp = loadCachedThumb(uid, ext)
        val iconRes = R.drawable.ic_file_doc
        val subLabel = listOfNotNull(
            ext.trimStart('.').ifBlank { "FILE" },
            "${kb}KB",
            if (sub.isNotBlank()) sub else cat,
        ).joinToString(" · ")

        val moreBtn = ImageButton(context).apply {
            setImageResource(R.drawable.ic_more_vert)
            imageTintList = ColorStateList.valueOf(p.muted)
            background = GradientDrawable().apply { setColor(Color.TRANSPARENT) }
            setPadding(d(6), d(6), d(6), d(6))
            setOnClickListener { onMenu(it, doc) }
        }

        when (viewMode) {
            ViewMode.GRID -> {
                val col = LinearLayout(context).apply {
                    orientation = LinearLayout.VERTICAL
                    setPadding(d(10), d(10), d(10), d(10))
                }
                val thumbFrame = FrameLayout(context).apply {
                    layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, d(106))
                    background = UiKit.roundedBg(p.cardAlt, p.border, 12, 1, context)
                    clipToOutline = true
                }
                if (thumbBmp != null) {
                    thumbFrame.addView(ImageView(context).apply {
                        setImageBitmap(thumbBmp)
                        scaleType = ImageView.ScaleType.CENTER_CROP
                        layoutParams = FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT)
                    })
                } else {
                    thumbFrame.addView(ImageView(context).apply {
                        setImageResource(iconRes)
                        imageTintList = ColorStateList.valueOf(p.cyan)
                        layoutParams = FrameLayout.LayoutParams(d(34), d(34), Gravity.CENTER)
                    })
                }
                if (cached) {
                    thumbFrame.addView(TextView(context).apply {
                        text = "✓"
                        textSize = 10f
                        setTextColor(Color.WHITE)
                        background = UiKit.roundedBg(p.emerald, p.emerald, 99, 0, context)
                        setPadding(d(6), d(2), d(6), d(2))
                        layoutParams = FrameLayout.LayoutParams(FrameLayout.LayoutParams.WRAP_CONTENT, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.TOP or Gravity.END).apply {
                            setMargins(d(6), d(6), d(6), d(6))
                        }
                    })
                }
                if (isSelected) {
                    thumbFrame.addView(ImageView(context).apply {
                        setImageResource(R.drawable.ic_check)
                        imageTintList = ColorStateList.valueOf(Color.BLACK)
                        background = UiKit.roundedBg(p.cyan, Color.WHITE, 99, 1, context)
                        setPadding(d(4), d(4), d(4), d(4))
                        layoutParams = FrameLayout.LayoutParams(d(24), d(24), Gravity.TOP or Gravity.START).apply {
                            setMargins(d(6), d(6), d(6), d(6))
                        }
                    })
                }
                col.addView(thumbFrame)

                val foot = LinearLayout(context).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    setPadding(0, d(8), 0, 0)
                }
                val txtCol = LinearLayout(context).apply {
                    orientation = LinearLayout.VERTICAL
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                    addView(TextView(context).apply {
                        text = title
                        textSize = 13f
                        typeface = UiKit.fontBold(context)
                        setTextColor(p.text)
                        maxLines = 1
                        ellipsize = TextUtils.TruncateAt.END
                    })
                    addView(TextView(context).apply {
                        text = subLabel
                        textSize = 11f
                        typeface = UiKit.fontRegular(context)
                        setTextColor(p.muted)
                        maxLines = 1
                        ellipsize = TextUtils.TruncateAt.END
                    })
                }
                foot.addView(txtCol)
                foot.addView(moreBtn)
                col.addView(foot)
                card.addView(col)
            }

            ViewMode.TILE -> {
                val row = LinearLayout(context).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    setPadding(d(12), d(10), d(8), d(10))
                }
                val thumbFrame = FrameLayout(context).apply {
                    layoutParams = LinearLayout.LayoutParams(d(64), d(64)).apply { rightMargin = d(12) }
                    background = UiKit.roundedBg(p.cardAlt, p.border, 13, 1, context)
                    clipToOutline = true
                }
                if (thumbBmp != null) {
                    thumbFrame.addView(ImageView(context).apply {
                        setImageBitmap(thumbBmp)
                        scaleType = ImageView.ScaleType.CENTER_CROP
                        layoutParams = FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT)
                    })
                } else {
                    thumbFrame.addView(ImageView(context).apply {
                        setImageResource(iconRes)
                        imageTintList = ColorStateList.valueOf(p.cyan)
                        layoutParams = FrameLayout.LayoutParams(d(28), d(28), Gravity.CENTER)
                    })
                }
                val txtCol = LinearLayout(context).apply {
                    orientation = LinearLayout.VERTICAL
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                    addView(TextView(context).apply {
                        text = title
                        textSize = 14f
                        typeface = UiKit.fontBold(context)
                        setTextColor(p.text)
                        maxLines = 1
                        ellipsize = TextUtils.TruncateAt.END
                    })
                    addView(TextView(context).apply {
                        text = subLabel
                        textSize = 11.5f
                        typeface = UiKit.fontRegular(context)
                        setTextColor(p.muted)
                        maxLines = 1
                        ellipsize = TextUtils.TruncateAt.END
                    })
                }
                row.addView(thumbFrame)
                row.addView(txtCol)
                row.addView(moreBtn)
                card.addView(row)
            }

            ViewMode.LIST -> {
                val row = LinearLayout(context).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    setPadding(d(12), d(9), d(6), d(9))
                }
                val badge = FrameLayout(context).apply {
                    layoutParams = LinearLayout.LayoutParams(d(38), d(38)).apply { rightMargin = d(10) }
                    background = UiKit.roundedBg(if (isSelected) p.cyan else p.cardAlt, p.border, 10, 1, context)
                }
                badge.addView(ImageView(context).apply {
                    setImageResource(if (isSelected) R.drawable.ic_check else iconRes)
                    imageTintList = ColorStateList.valueOf(if (isSelected) Color.BLACK else p.cyan)
                    layoutParams = FrameLayout.LayoutParams(d(18), d(18), Gravity.CENTER)
                })
                val txtCol = LinearLayout(context).apply {
                    orientation = LinearLayout.VERTICAL
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                    addView(TextView(context).apply {
                        text = title
                        textSize = 13.5f
                        typeface = UiKit.fontSemiBold(context)
                        setTextColor(p.text)
                        maxLines = 1
                        ellipsize = TextUtils.TruncateAt.END
                    })
                    addView(TextView(context).apply {
                        text = subLabel
                        textSize = 11f
                        typeface = UiKit.fontRegular(context)
                        setTextColor(p.muted)
                        maxLines = 1
                        ellipsize = TextUtils.TruncateAt.END
                    })
                }
                row.addView(badge)
                row.addView(txtCol)
                row.addView(moreBtn)
                card.addView(row)
            }
        }
        root.addView(card)
    }

    private fun loadCachedThumb(uid: String, ext: String): Bitmap? {
        val raw = (if (ext == ".PDF") cache.getPreviewOrNull(uid, 1) else cache.getDocOrNull(uid)) ?: return null
        if (raw == null) return null
        val opts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(raw, 0, raw.size, opts)
        var sample = 1
        while (opts.outWidth / sample > 260 || opts.outHeight / sample > 260) sample *= 2
        val dOpts = BitmapFactory.Options().apply { inSampleSize = sample }
        return try {
            BitmapFactory.decodeByteArray(raw, 0, raw.size, dOpts)
        } catch (_: Exception) {
            null
        }
    }
}
