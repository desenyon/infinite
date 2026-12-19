import AppKit
import ApplicationServices
import Testing
@testable import Infinite

struct WindowDisplayTests {
    // AppKit points on the ultrawide primary, the 2x laptop and a vertical
    // monitor extending above and below the primary.
    private let screens: [ShelfItem.Display] = [
        ("Wide", CGRect(x: 0, y: 0, width: 3440, height: 1440)),
        ("Retina", CGRect(x: 3440, y: 109, width: 1512, height: 982)),
        ("Portrait", CGRect(x: -1080, y: -192, width: 1080, height: 1920)),
    ]

    @Test func mapsGlobalTopLeftPoints() {
        func name(x: CGFloat, y: CGFloat) -> String? {
            ShelfItem.displayName(for: CGRect(x: x, y: y, width: 100, height: 80), screens: screens)
        }
        #expect(name(x: 15, y: 30) == "Wide")
        #expect(name(x: -1060, y: -250) == "Portrait")
        #expect(name(x: -105, y: 1545) == "Portrait")
        #expect(name(x: 4850, y: 1245) == "Retina")
        #expect(name(x: 3600, y: 130) == nil)
        #expect(name(x: 3600, y: 1331) == nil)
        #expect(name(x: -1180, y: 0) == nil)
    }

    @Test func usesLargestVisibleArea() {
        let a = CGRect(x: -60, y: 80, width: 100, height: 120)
        let b = CGRect(x: 3300, y: 50, width: 480, height: 350)
        let c = CGRect(x: 3300, y: 350, width: 480, height: 350)
        #expect(ShelfItem.displayName(for: a, screens: screens) == "Portrait")
        #expect(ShelfItem.displayName(for: b, screens: screens) == "Wide")
        #expect(ShelfItem.displayName(for: c, screens: screens) == "Retina")
        #expect(ShelfItem.displayName(for: c, screens: []) == nil)
    }

    @Test func rejectsInvalidAXGeometry() throws {
        var p = CGPoint(x: -500, y: -155)
        var s = CGSize(width: 320, height: 220)
        var error = AXError.attributeUnsupported
        let origin = try #require(AXValueCreate(.cgPoint, &p))
        let size = try #require(AXValueCreate(.cgSize, &s))
        let unsupported = try #require(AXValueCreate(.axError, &error))
        #expect(ShelfItem.windowFrame(position: origin, size: size) == CGRect(origin: p, size: s))
        #expect(ShelfItem.windowFrame(position: NSNull(), size: size) == nil)
        #expect(ShelfItem.windowFrame(position: origin, size: unsupported) == nil)
        #expect(ShelfItem.windowFrame(position: size, size: origin) == nil)
        for frame in [CGRect.zero, .infinite, .null,
                      CGRect(x: CGFloat.nan, y: 40, width: 10, height: 10),
                      CGRect(x: 90, y: 40, width: -50, height: 40)] {
            #expect(ShelfItem.displayName(for: frame, screens: screens) == nil)
        }
    }

    @Test func stagedThumbnailRequiresExactWindowAndSubstantialShrinkage() {
        let window = ShelfWindow(pid: 11, id: 42)
        let before = [window: CGSize(width: 260, height: 100)]
        let strip = CGSize(width: 48, height: 40)
        #expect(ShelfWindow.thumbnails(before: before, after: [window: strip]) == [11])
        for after in [
            [:], before,
            [ShelfWindow(pid: 12, id: 42): strip],
            [ShelfWindow(pid: 11, id: 43): strip],
            [window: .zero],
            [window: CGSize(width: 48, height: 100)],
            [window: CGSize(width: 260, height: 40)],
        ] {
            #expect(ShelfWindow.thumbnails(before: before, after: after).isEmpty)
        }
        #expect(ShelfWindow.thumbnails(before: [:], after: [window: strip]).isEmpty)
        #expect(ShelfWindow.thumbnails(before: [window: CGSize(width: 1200, height: 800)],
                                       after: [window: CGSize(width: 400, height: 300)]).isEmpty)
    }
}
