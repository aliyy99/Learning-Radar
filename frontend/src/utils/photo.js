// Prepares photos for upload: phone photos are scaled down (long side ≤ MAX_SIDE, JPEG) so they upload fast and
// stay under the server limit, while text stays readable. Formats the browser cannot draw (e.g. HEIC outside
// Safari) are sent as they are; the server checks the type.

export const MAX_PHOTOS = 6
const MAX_SIDE = 2200
const QUALITY = 0.85
const MAX_RAW_BYTES = 8 * 1024 * 1024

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
    if (scale === 1 && file.type === 'image/jpeg' && file.size <= MAX_RAW_BYTES) return readAsDataUrl(file)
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

/** Files from an <input type="file"> -> data URLs ready for the API. Throws an Error with a readable message. */
export async function preparePhotos(fileList) {
  const files = [...(fileList ?? [])]
  if (!files.length) throw new Error('Choose at least one photo.')
  if (files.length > MAX_PHOTOS) throw new Error(`At most ${MAX_PHOTOS} photos can be read at once.`)
  const out = []
  for (const file of files) {
    if (file.type && !file.type.startsWith('image/')) throw new Error(`“${file.name}” is not an image.`)
    let data
    try {
      data = await shrink(file)
    } catch {
      if (file.size > MAX_RAW_BYTES) throw new Error(`“${file.name}” is too large (max 8 MB).`)
      data = await readAsDataUrl(file)
    }
    out.push(data)
  }
  return out
}
