import CoreGraphics
import Testing
@testable import OpenDiveCore

@Suite("Frame sampling")
struct FrameSamplingTests {
    @Test func encodedSizeKeepsTheLongEdgeWithinTheLimit() {
        let size = FrameSampling.encodedSize(for: CGSize(width: 3024, height: 1964))
        #expect(size.width == 1280)
        #expect(size.height == 831)
    }

    @Test func streamSizesAreWholeMacroblocks() {
        let builtIn = FrameSampling.streamSize(for: CGSize(width: 3024, height: 1964))
        #expect(builtIn.width == 1184 && builtIn.height == 768)
        let external = FrameSampling.streamSize(for: CGSize(width: 1920, height: 1080))
        #expect(external.width == 1280 && external.height == 720)
        let portrait = FrameSampling.streamSize(for: CGSize(width: 1080, height: 1920))
        #expect(portrait.width == 720 && portrait.height == 1280)
        let small = FrameSampling.streamSize(for: CGSize(width: 1000, height: 700))
        #expect(small.width == 1008 && small.height == 704)
        for size in [CGSize(width: 3024, height: 1964), CGSize(width: 3440, height: 1440), CGSize(width: 2560, height: 1600)] {
            let stream = FrameSampling.streamSize(for: size)
            #expect((stream.width / 16) * (stream.height / 16) <= FrameSampling.maximumMacroblocks, "\(size)")
            #expect(stream.width % 16 == 0 && stream.height % 16 == 0, "\(size)")
        }
    }

    @Test func portraitDisplayLimitsTheHeight() {
        let size = FrameSampling.encodedSize(for: CGSize(width: 1080, height: 1920))
        #expect(size.height == 1280)
        #expect(size.width == 720)
    }

    @Test func smallDisplaysAreNotUpscaled() {
        let size = FrameSampling.encodedSize(for: CGSize(width: 1024, height: 768))
        #expect(size == CGSize(width: 1024, height: 768))
    }

    @Test func thumbnailIs64By40Grayscale() throws {
        let image = try #require(Self.solidImage(gray: 1.0, width: 300, height: 200))
        let thumb = FrameSampling.thumbnail(of: image)
        #expect(thumb.count == FrameSampling.thumbnailWidth * FrameSampling.thumbnailHeight)
        #expect(thumb.count == 64 * 40)
        #expect(thumb.allSatisfy { $0 > 240 })
    }

    @Test func thumbnailReflectsContent() throws {
        let black = try #require(Self.solidImage(gray: 0, width: 128, height: 80))
        #expect(FrameSampling.thumbnail(of: black).allSatisfy { $0 < 15 })
    }

    // MARK: Display under the pointer

    let laptop = CGRect(x: 0, y: 0, width: 1512, height: 982)
    let external = CGRect(x: -2560, y: -300, width: 2560, height: 1440)

    @Test func picksTheDisplayUnderThePointer() {
        let displays: [(id: UInt32, frame: CGRect)] = [(1, laptop), (2, external)]
        #expect(FrameSampling.display(under: CGPoint(x: 100, y: 100), among: displays) == 1)
        #expect(FrameSampling.display(under: CGPoint(x: -100, y: 1000), among: displays) == 2)
    }

    @Test func pointerOutsideEveryDisplayPicksTheNearest() {
        let displays: [(id: UInt32, frame: CGRect)] = [(1, laptop), (2, external)]
        #expect(FrameSampling.display(under: CGPoint(x: 1600, y: 500), among: displays) == 1)
        #expect(FrameSampling.display(under: CGPoint(x: -3000, y: 0), among: displays) == 2)
    }

    @Test func noDisplays() {
        #expect(FrameSampling.display(under: .zero, among: []) == nil)
    }

    static func solidImage(gray: CGFloat, width: Int, height: Int) -> CGImage? {
        let ctx = CGContext(
            data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        )
        ctx?.setFillColor(CGColor(red: gray, green: gray, blue: gray, alpha: 1))
        ctx?.fill(CGRect(x: 0, y: 0, width: width, height: height))
        return ctx?.makeImage()
    }
}
