// Export the actual Astra ribbon for the README. See Developer/STATUS.md.
import AppKit

@main struct RenderMark {
    static func main() throws {
        guard CommandLine.arguments.count == 2 else { fatalError("Expected an output folder") }
        let folder = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let size = CGSize(width: 176, height: 96)
        let context = CGContext(data: nil, width: Int(size.width), height: Int(size.height),
                                bitsPerComponent: 8, bytesPerRow: 0,
                                space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        for index in 0..<60 {
            let phase = Double(index) / 60
            context.clear(CGRect(origin: .zero, size: size))
            AstraRibbon.draw(in: context, size: size, phase: phase + 0.16,
                             level: 0.45 + 0.25 * sin(phase * 6 * .pi))
            let frame = NSBitmapImageRep(cgImage: context.makeImage()!)
            let file = folder.appendingPathComponent(String(format: "astra-%02d.png", index))
            try frame.representation(using: .png, properties: [:])!.write(to: file)
        }
    }
}
