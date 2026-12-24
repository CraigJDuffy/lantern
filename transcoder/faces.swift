// Finds the faces in pictures and describes each of them as a list of numbers: the closer two lists, the more alike the faces.
// Everything happens on this Mac, with the same part of macOS (Vision) that the Photos app sorts people with. Apple doesn't document the
// "faceprint" part of it, so it could change or go with a new macOS; Lantern then simply stops naming actors.
//
// faces < one picture path per line   ->  one line of JSON per picture: {"faces": [{"box": [x, y, w, h], "quality": q, "print": "base64 floats"}]}
// Box: parts of the picture, from the top left.
import Foundation
import Vision
import ImageIO

func value(_ o: NSObject, _ name: String) -> Any? { o.responds(to: Selector((name))) ? o.value(forKey: name) : nil }

func look(_ path: String) -> [String: Any] {
    guard let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil), let image = CGImageSourceCreateImageAtIndex(src, 0, nil) else { return ["error": "no picture"] }
    guard let kind = NSClassFromString("VNCreateFaceprintRequest") as? VNImageBasedRequest.Type else { return ["error": "no faceprints in this macOS"] }
    let find = VNDetectFaceRectanglesRequest(), sharp = VNDetectFaceCaptureQualityRequest(), describe = kind.init()
    let handler = VNImageRequestHandler(cgImage: image, options: [:])
    do {
        try handler.perform([find])
        let found = (find.results ?? []).sorted { $0.boundingBox.height > $1.boundingBox.height }.prefix(12)
        if found.isEmpty { return ["faces": []] }
        sharp.inputFaceObservations = Array(found)
        try handler.perform([sharp])
        let faces = sharp.results ?? Array(found)
        if describe.responds(to: Selector(("setForceFaceprintCreation:"))) { describe.setValue(true, forKey: "forceFaceprintCreation") }
        guard describe.responds(to: Selector(("setInputFaceObservations:"))) else { return ["error": "faceprints work differently in this macOS"] }
        describe.setValue(faces, forKey: "inputFaceObservations")
        try handler.perform([describe])
        var out: [[String: Any]] = []
        for case let f as VNFaceObservation in describe.results ?? [] {
            guard let print = value(f, "faceprint") as? NSObject, let data = value(print, "descriptorData") as? Data, let n = value(print, "elementCount") as? Int, n > 0, data.count == n * 4 else { continue }
            let b = f.boundingBox, q = faces.first { $0.uuid == f.uuid || $0.boundingBox == b }?.faceCaptureQuality ?? 0
            out.append(["box": [b.minX, 1 - b.maxY, b.width, b.height].map { ($0 * 10000).rounded() / 10000 }, "quality": Double(q), "print": data.base64EncodedString()])
        }
        return ["faces": out]
    } catch { return ["error": "\(error.localizedDescription)"] }
}

while let line = readLine() {
    let answer = autoreleasepool { look(line) }
    FileHandle.standardOutput.write((try? JSONSerialization.data(withJSONObject: answer)) ?? Data("{\"error\": \"?\"}".utf8))
    FileHandle.standardOutput.write(Data("\n".utf8))
}
