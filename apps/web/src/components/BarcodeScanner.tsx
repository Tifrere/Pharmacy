"use client";
import { tx } from "@/lib/i18n";
import { useEffect, useRef, useState } from "react";

/**
 * Scanner code-barres minimaliste : utilise l'API BarcodeDetector si disponible,
 * sinon fallback saisie manuelle. Aucune dépendance externe.
 */
export default function BarcodeScanner({
  onScan,
}: {
  onScan: (code: string) => void;
}) {
  const [manual, setManual] = useState("");
  const [supported, setSupported] = useState(false);
  const [scanning, setScanning] = useState(false);
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);

  useEffect(() => {
    setSupported("BarcodeDetector" in (window as any));
  }, []);

  async function startCamera() {
    if (!supported) return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
      });
      streamRef.current = stream;
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
      setScanning(true);

      const Detector = (window as any).BarcodeDetector;
      const detector = new Detector({ formats: ["ean_13", "code_128", "qr_code", "code_39"] });
      const tick = async () => {
        if (!videoRef.current || !scanning) return;
        try {
          const codes = await detector.detect(videoRef.current);
          if (codes.length > 0) {
            onScan(codes[0].rawValue);
            stopCamera();
            return;
          }
        } catch {
          /* ignore */
        }
        requestAnimationFrame(tick);
      };
      tick();
    } catch (e) {
      console.error(e);
    }
  }

  function stopCamera() {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    setScanning(false);
  }

  useEffect(() => () => stopCamera(), []);

  return (
    <div className="space-y-3">
      {supported && (
        <div>
          {!scanning ? (
            <button
              className="bg-black text-white px-4 py-2 rounded"
              onClick={startCamera}
            >
              {tx("Ouvrir la caméra")}
            </button>
          ) : (
            <button className="border px-4 py-2 rounded" onClick={stopCamera}>
              {tx("Fermer la caméra")}
            </button>
          )}
          <video
            ref={videoRef}
            className="mt-3 w-full max-w-sm rounded border"
            playsInline
            muted
          />
        </div>
      )}

      <div className="flex gap-2">
        <input
          className="border p-2 rounded flex-1"
          placeholder={tx("Saisir un code-barres…")}
          value={manual}
          onChange={(e) => setManual(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && manual.trim()) {
              onScan(manual.trim());
              setManual("");
            }
          }}
        />
        <button
          className="border px-4 py-2 rounded"
          onClick={() => {
            if (manual.trim()) {
              onScan(manual.trim());
              setManual("");
            }
          }}
        >
          {tx("Scanner")}
        </button>
      </div>
    </div>
  );
}
