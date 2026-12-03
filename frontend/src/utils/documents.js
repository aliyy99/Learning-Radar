// Prepares documents for upload. Any file type is accepted (photo, scan, PDF, Word, PowerPoint, Excel, text, ...);
// the server detects the type from the content and tells the teacher if it cannot read a file.
// Phone photos are scaled down (long side ≤ MAX_SIDE, JPEG) so they upload fast while text stays readable.
// Other files are sent as they are.

export const MAX_FILES = 10
const MAX_SIDE = 2200
const QUALITY = 0.85
const MAX_PHOTO_BYTES = 8 * 1024 * 1024
const MAX_FILE_BYTES = 25 * 1024 * 1024
const MAX_TOTAL_BYTES = 40 * 1024 * 1024
// Formats the browser can draw and that are worth shrinking
const SHRINKABLE = ['image/jpeg', 'image/png', 'image/webp', 'image/bmp', 'image/gif']

function readAsDataUrl(blob) {
  return new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(r.result)
    r.onerror = () => reject(r.error)
    r.readAsDataURL(blob)
  })
}

async function shrink(file) {
  const bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' })
  try {
    const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height))
    // Small images that are already JPEG are sent unchanged
    if (scale === 1 && file.type === 'image/jpeg' && file.size <= MAX_PHOTO_BYTES) return readAsDataUrl(file)
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(bitmap.width * scale)
    canvas.height = Math.round(bitmap.height * scale)
    const ctx = canvas.getContext('2d')
    ctx.fillStyle = '#fff' // transparent PNGs become white paper, not black
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    return canvas.toDataURL('image/jpeg', QUALITY)
  } finally {
    bitmap.close?.()
  }
}

/** Files from an <input type="file"> -> [{ name, data }] ready for the API. Throws an Error with a readable message. */
export async function prepareDocuments(fileList) {
  const files = [...(fileList ?? [])]
  if (!files.length) throw new Error('Choose at least one file.')
  if (files.length > MAX_FILES) throw new Error(`At most ${MAX_FILES} files can be read at once.`)
  const out = []
  let total = 0
  for (const file of files) {
    let data = null
    if (SHRINKABLE.includes(file.type)) {
      try {
        data = await shrink(file)
      } catch {
        data = null // the browser could not draw it; send the original
      }
    }
    if (data === null) {
      if (file.size > MAX_FILE_BYTES) throw new Error(`“${file.name}” is too large (max 25 MB).`)
      data = await readAsDataUrl(file)
    }
    total += data.length * 0.75
    if (total > MAX_TOTAL_BYTES) throw new Error('The files are too large in total (max 40 MB). Upload fewer at once.')
    out.push({ name: file.name, data })
  }
  return out
}
