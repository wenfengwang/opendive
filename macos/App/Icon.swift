import SwiftUI

@main
struct Icon {
    @MainActor static func main() throws {
        let art = ZStack {
            RoundedRectangle(cornerRadius: 192, style: .continuous)
                .fill(.linearGradient(colors: [.white, Color(red: 0.77, green: 0.96, blue: 0.95)],
                                      startPoint: .topLeading, endPoint: .bottomTrailing))
                .frame(width: 828, height: 828)
                .shadow(color: .black.opacity(0.18), radius: 22, y: 18)
            Wing().frame(width: 690, height: 690).offset(y: 18)
        }.frame(width: 1024, height: 1024)
        let renderer = ImageRenderer(content: art)
        let directory = URL(filePath: CommandLine.arguments[1], directoryHint: .isDirectory)
        for size in [16, 32, 128, 256, 512] {
            for scale in [1, 2] {
                renderer.scale = CGFloat(size * scale) / 1024
                let suffix = scale == 1 ? "" : "@2x"
                let file = directory.appending(path: "icon_\(size)x\(size)\(suffix).png")
                guard let image = renderer.cgImage,
                      let data = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])
                else { throw CocoaError(.fileWriteUnknown) }
                try data.write(to: file)
            }
        }
    }
}
