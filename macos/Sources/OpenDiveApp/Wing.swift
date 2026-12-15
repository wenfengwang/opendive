import SwiftUI

/// A folded wing shared by the panel and the app icon.
struct Wing: View {
    var body: some View {
        Canvas { context, size in
            context.scaleBy(x: size.width / 100, y: size.height / 100)
            func fold(_ points: [CGPoint], _ colors: [Color]) {
                var path = Path()
                path.addLines(points)
                path.closeSubpath()
                context.fill(path, with: .linearGradient(
                    Gradient(colors: colors), startPoint: .init(x: 36, y: 14), endPoint: .init(x: 60, y: 89)
                ))
            }
            let nose = CGPoint(x: 54, y: 91)
            let crease = CGPoint(x: 49, y: 43)
            let tip = CGPoint(x: 96, y: 7)
            let deep = Color(red: 0, green: 0.27, blue: 0.34)
            let teal = Color(red: 0, green: 0.65, blue: 0.62)
            let mist = Color(red: 0.34, green: 0.93, blue: 0.84)
            fold([.init(x: 5, y: 20), crease, nose, .init(x: 31, y: 61)], [teal, deep])
            fold([nose, .init(x: 28, y: 47), crease], [teal, .indigo])
            fold([crease, tip, .init(x: 76, y: 59), nose], [mist, teal])
            fold([tip, .init(x: 71, y: 61), nose], [teal, deep])
        }
    }
}
