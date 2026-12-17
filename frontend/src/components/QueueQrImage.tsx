import { toDataURL } from 'qrcode'
import { useEffect, useState } from 'react'

export function QueueQrImage({ joinUrl }: { joinUrl: string }) {
  const [image, setImage] = useState<string>()
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let active = true
    toDataURL(joinUrl, { scale: 12 })
      .then((url) => {
        if (active) setImage(url)
      })
      .catch(() => {
        if (active) setFailed(true)
      })
    return () => {
      active = false
    }
  }, [joinUrl])

  if (failed) return <p role="alert">Не удалось создать QR-код.</p>
  if (!image) return null
  return <img className="queue-qr-image" src={image} alt="QR-код для записи в очередь" />
}
