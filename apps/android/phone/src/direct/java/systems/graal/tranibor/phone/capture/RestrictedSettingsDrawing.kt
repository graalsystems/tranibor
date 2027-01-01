package systems.graal.tranibor.phone.capture

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.view.View
import systems.graal.tranibor.phone.R

/**
 * A sketch of the settings screen of this application, with what to press circled: the three dots, then
 * "Allow restricted settings". Manufacturers draw theirs differently.
 */
class RestrictedSettingsDrawing(context: Context) : View(context) {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val unit = resources.displayMetrics.density

    init {
        contentDescription = context.getString(R.string.restricted_drawing)
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) =
        setMeasuredDimension(MeasureSpec.getSize(widthMeasureSpec), (HEIGHT * unit).toInt())

    override fun onDraw(canvas: Canvas) {
        val wide = width.toFloat()
        box(canvas, 0f, 0f, wide, (HEIGHT - 8) * unit, Color.rgb(238, 238, 238))
        text(canvas, context.getString(R.string.restricted_app_info), 16f, 32f, Color.BLACK)
        // The three dots, circled.
        val dots = wide - 28 * unit
        paint.style = Paint.Style.FILL
        paint.color = Color.BLACK
        for (y in listOf(19f, 26f, 33f)) canvas.drawCircle(dots, y * unit, 2.2f * unit, paint)
        ring(canvas, dots - 16 * unit, 10f * unit, dots + 16 * unit, 42f * unit)
        // The menu they open.
        box(canvas, wide * 0.3f, 46f * unit, wide - 12 * unit, 86f * unit, Color.WHITE)
        text(canvas, context.getString(R.string.restricted_menu), 0f, 71f, Color.BLACK, wide * 0.3f + 10 * unit)
        ring(canvas, wide * 0.3f, 46f * unit, wide - 12 * unit, 86f * unit)
        text(canvas, context.getString(R.string.restricted_permissions), 16f, 116f, Color.DKGRAY)
    }

    private fun box(canvas: Canvas, left: Float, top: Float, right: Float, bottom: Float, color: Int) {
        paint.style = Paint.Style.FILL
        paint.color = color
        canvas.drawRoundRect(left, top, right, bottom, 8 * unit, 8 * unit, paint)
    }

    private fun ring(canvas: Canvas, left: Float, top: Float, right: Float, bottom: Float) {
        paint.style = Paint.Style.STROKE
        paint.strokeWidth = 3 * unit
        paint.color = Color.rgb(211, 47, 47)
        canvas.drawRoundRect(left, top, right, bottom, 10 * unit, 10 * unit, paint)
    }

    private fun text(canvas: Canvas, words: String, x: Float, baseline: Float, color: Int, at: Float = x * unit) {
        paint.style = Paint.Style.FILL
        paint.color = color
        paint.textSize = 14 * unit
        canvas.drawText(words, at, baseline * unit, paint)
    }

    private companion object {
        const val HEIGHT = 140
    }
}
