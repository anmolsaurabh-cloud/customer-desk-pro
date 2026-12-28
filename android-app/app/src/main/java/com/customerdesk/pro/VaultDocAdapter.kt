package com.customerdesk.pro

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.text.TextUtils
import android.util.LruCache
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.recyclerview.widget.DiffUtil
import androidx.recyclerview.widget.RecyclerView
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * High-FPS Modular Document Gallery Adapter (Grid / Tile / List).
 * Zero UI-thread decrypt/decode: thumbnails decode asynchronously off-thread
 * into an in-memory LruCache, using DiffUtil and stable IDs for lag-free scroll.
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

    companion object {
        private val maxKb = (Runtime.getRuntime().maxMemory() / 1024L).toInt()
        private val cacheKb = (maxKb / 8).coerceIn(8 * 1024, 36 * 1024)
        private val thumbCache = object : LruCache<String, Bitmap>(cacheKb) {
            override fun sizeOf(key: String, bitmap: Bitmap): Int = (bitmap.byteCount / 1024).coerceAtLeast(1)
        }
    }

    private val thumbScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var items: List<JSONObject> = emptyList()
    var viewMode: ViewMode = ViewMode.GRID
        private set
    val selectedUids: LinkedHashSet<String> = linkedSetOf()

    val isMultiSelect: Boolean
        get() = selectedUids.isNotEmpty()

    init {
        setHasStableIds(true)
    }

    class Holder(val root: FrameLayout) : RecyclerView.ViewHolder(root)

    override fun getItemId(position: Int): Long = items[position].optString("doc_uid").hashCode().toLong()

    fun invalidateThumb(docUid: String) {
        thumbCache.remove(docUid)
        val idx = items.indexOfFirst { it.optString("doc_uid") == docUid }
        if (idx >= 0) notifyItemChanged(idx)
    }

    fun submitList(newItems: List<JSONObject>, mode: ViewMode) {
        val oldItems = items
        val modeChanged = viewMode != mode
        items = newItems
        viewMode = mode

        val valid = newItems.map { it.optString("doc_uid") }.toSet()
        if (selectedUids.retainAll(valid)) {
            onSelectionChanged(selectedUids.toSet())
        }

        if (modeChanged || oldItems.isEmpty() || newItems.isEmpty()) {
            notifyDataSetChanged()
            return
        }

        val diff = DiffUtil.calculateDiff(
            object : DiffUtil.Callback() {
                override fun getOldListSize(): Int = oldItems.size
                override fun getNewListSize(): Int = newItems.size
                override fun areItemsTheSame(o: Int, n: Int): Boolean =
                    oldItems[o].optString("doc_uid") == newItems[n].optString("doc_uid")
                override fun areContentsTheSame(o: Int, n: Int): Boolean {
                    val a = oldItems[o]
                    val b = newItems[n]
                    return a.optString("title") == b.optString("title") &&
                        a.optString("category") == b.optString("category") &&
                        a.optString("sub_category") == b.optString("sub_category") &&
                        a.optInt("version_num", 1) == b.optInt("version_num", 1) &&
                        a.optInt("size_bytes", 0) == b.optInt("size_bytes", 0)
                }
            },
        )
        diff.dispatchUpdatesTo(this)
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
        val idx = items.indexOfFirst { it.optString("doc_uid") == uid }
        onSelectionChanged(selectedUids.toSet())
        if (idx >= 0) notifyItemChanged(idx) else notifyDataSetChanged()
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
        val title = doc.optString("title", uid).ifBlank { uid }
        val ext = doc.optString("ext", "").uppercase()
        val cat = doc.optString("category", "General")
        val sub = doc.optString("sub_category")
        val ver = doc.optInt("version_num", 1)
        val kb = (doc.optInt("size_bytes", 0) / 1024).coerceAtLeast(1)
        val isSelected = selectedUids.contains(uid)

        val root = holder.root
        root.removeAllViews()

        val card = UiKit.card(context, p, 16).apply {
            if (isSelected) {
                strokeColor = p.cyan
                strokeWidth = d(2)
                setCardBackgroundColor(UiKit.mixColors(p.card, p.cyan, 0.28f, 215))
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

        val extClean = ext.trimStart('.').ifBlank { "FILE" }
        val locLabel = if (sub.isNotBlank()) sub else cat
        val subLabel = "$extClean · ${kb}KB · v$ver"

        val moreBtn = ImageButton(context).apply {
            setImageResource(R.drawable.ic_more_vert)
            imageTintList = ColorStateList.valueOf(p.muted)
            background = GradientDrawable().apply { setColor(Color.TRANSPARENT) }
            setPadding(d(6), d(6), d(6), d(6))
            setOnClickListener { onMenu(it, doc) }
        }

        val thumbKey = "$uid:$ver"

        when (viewMode) {
            ViewMode.GRID -> {
                val col = LinearLayout(context).apply {
                    orientation = LinearLayout.VERTICAL
                    setPadding(d(10), d(10), d(10), d(10))
                }
                val thumbFrame = FrameLayout(context).apply {
                    layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, d(104))
                    background = UiKit.roundedBg(p.cardAlt, p.border, 12, 1, context)
                    clipToOutline = true
                    tag = thumbKey
                }
                bindThumbAsync(thumbFrame, uid, ext, ver, thumbKey, p, isLarge = true)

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
                        textSize = 13.5f
                        typeface = UiKit.fontBold(context)
                        setTextColor(p.text)
                        maxLines = 1
                        ellipsize = TextUtils.TruncateAt.END
                    })
                    addView(TextView(context).apply {
                        text = "$subLabel · $locLabel"
                        textSize = 10.5f
                        typeface = UiKit.fontMono(context)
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
                    tag = thumbKey
                }
                bindThumbAsync(thumbFrame, uid, ext, ver, thumbKey, p, isLarge = false)
                if (isSelected) {
                    thumbFrame.addView(ImageView(context).apply {
                        setImageResource(R.drawable.ic_check)
                        imageTintList = ColorStateList.valueOf(Color.BLACK)
                        background = UiKit.roundedBg(p.cyan, Color.WHITE, 99, 1, context)
                        setPadding(d(3), d(3), d(3), d(3))
                        layoutParams = FrameLayout.LayoutParams(d(20), d(20), Gravity.TOP or Gravity.START).apply {
                            setMargins(d(4), d(4), d(4), d(4))
                        }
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
                        text = "$subLabel · $locLabel"
                        textSize = 11f
                        typeface = UiKit.fontMono(context)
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
                    setPadding(d(10), d(8), d(6), d(8))
                }
                val thumbFrame = FrameLayout(context).apply {
                    layoutParams = LinearLayout.LayoutParams(d(42), d(42)).apply { rightMargin = d(10) }
                    background = UiKit.roundedBg(if (isSelected) p.cyan else p.cardAlt, p.border, 10, 1, context)
                    clipToOutline = true
                    tag = thumbKey
                }
                if (isSelected) {
                    thumbFrame.addView(ImageView(context).apply {
                        setImageResource(R.drawable.ic_check)
                        imageTintList = ColorStateList.valueOf(Color.BLACK)
                        layoutParams = FrameLayout.LayoutParams(d(18), d(18), Gravity.CENTER)
                    })
                } else {
                    bindThumbAsync(thumbFrame, uid, ext, ver, thumbKey, p, isLarge = false)
                }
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
                        text = "$subLabel · $locLabel"
                        textSize = 10.5f
                        typeface = UiKit.fontMono(context)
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
        }
        root.addView(card)
    }

    private fun bindThumbAsync(
        frame: FrameLayout,
        uid: String,
        ext: String,
        ver: Int,
        thumbKey: String,
        p: UiKit.Palette,
        isLarge: Boolean,
    ) {
        val d = { v: Int -> UiKit.dp(context, v) }
        val cachedBmp = thumbCache.get(thumbKey)
        if (cachedBmp != null) {
            frame.addView(ImageView(context).apply {
                setImageBitmap(cachedBmp)
                scaleType = ImageView.ScaleType.CENTER_CROP
                layoutParams = FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT)
            })
            return
        }

        val placeholder = ImageView(context).apply {
            setImageResource(R.drawable.ic_file_doc)
            imageTintList = ColorStateList.valueOf(p.cyan)
            val sz = d(if (isLarge) 32 else 22)
            layoutParams = FrameLayout.LayoutParams(sz, sz, Gravity.CENTER)
        }
        frame.addView(placeholder)

        thumbScope.launch {
            val bmp = decodeThumbFromDisk(uid, ext)
            if (bmp != null) {
                thumbCache.put(thumbKey, bmp)
                withContext(Dispatchers.Main) {
                    if (frame.tag == thumbKey && frame.isAttachedToWindow) {
                        frame.removeView(placeholder)
                        frame.addView(
                            ImageView(context).apply {
                                setImageBitmap(bmp)
                                scaleType = ImageView.ScaleType.CENTER_CROP
                                layoutParams = FrameLayout.LayoutParams(
                                    FrameLayout.LayoutParams.MATCH_PARENT,
                                    FrameLayout.LayoutParams.MATCH_PARENT,
                                )
                            },
                            0,
                        )
                    }
                }
            }
        }
    }

    private fun decodeThumbFromDisk(uid: String, ext: String): Bitmap? {
        val raw = if (ext == ".PDF") cache.getPreviewOrNull(uid, 1) else cache.getDocOrNull(uid)
        if (raw == null || raw.isEmpty()) return null
        val opts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(raw, 0, raw.size, opts)
        if (opts.outWidth <= 0 || opts.outHeight <= 0) return null
        var sample = 1
        while (opts.outWidth / sample > 280 || opts.outHeight / sample > 280) sample *= 2
        val dOpts = BitmapFactory.Options().apply {
            inSampleSize = sample
            inPreferredConfig = Bitmap.Config.RGB_565
        }
        return try {
            BitmapFactory.decodeByteArray(raw, 0, raw.size, dOpts)
        } catch (_: Exception) {
            null
        }
    }
}
