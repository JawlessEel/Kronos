import SwiftUI

#if os(iOS)
import UIKit

/// Passthrough window that only intercepts touches on the floating keyboard-hide toggle button.
private final class AWKeyboardPassThroughWindow: UIWindow {
    weak var targetButton: UIButton?

    override func hitTest(_ point: CGPoint, with event: UIEvent?) -> UIView? {
        guard let button = targetButton, !button.isHidden, button.alpha > 0.01 else {
            return nil
        }
        let pointInButton = convert(point, to: button)
        if button.bounds.insetBy(dx: -6, dy: -6).contains(pointInButton) {
            return button
        }
        return nil
    }
}

/// Manages a floating, non-focus-stealing "Hide" keyboard toggle pill above the active iOS keyboard.
/// Works across SwiftUI TextField/TextEditor/SecureField, sheets, fullScreenCovers, and WKWebView.
@MainActor
final class AWKeyboardHideController: NSObject {
    static let shared = AWKeyboardHideController()
    static let enabledDefaultsKey = "aw.keyboardHideToggleEnabled"

    private var isInstalled = false
    private weak var activeScene: UIWindowScene?
    private var overlayWindow: AWKeyboardPassThroughWindow?
    private var hideButton: UIButton?
    private var bottomConstraint: NSLayoutConstraint?

    private override init() {
        super.init()
    }

    var isEnabled: Bool {
        get {
            if UserDefaults.standard.object(forKey: Self.enabledDefaultsKey) == nil {
                return true
            }
            return UserDefaults.standard.bool(forKey: Self.enabledDefaultsKey)
        }
        set {
            UserDefaults.standard.set(newValue, forKey: Self.enabledDefaultsKey)
            if !newValue {
                hideOverlay(duration: 0.15)
            }
        }
    }

    func install() {
        guard !isInstalled else { return }
        isInstalled = true

        let nc = NotificationCenter.default
        nc.addObserver(
            self,
            selector: #selector(keyboardWillChangeFrame(_:)),
            name: UIResponder.keyboardWillChangeFrameNotification,
            object: nil
        )
        nc.addObserver(
            self,
            selector: #selector(keyboardWillHide(_:)),
            name: UIResponder.keyboardWillHideNotification,
            object: nil
        )
        nc.addObserver(
            self,
            selector: #selector(keyboardDidHide(_:)),
            name: UIResponder.keyboardDidHideNotification,
            object: nil
        )
    }

    @objc private func keyboardWillChangeFrame(_ note: Notification) {
        guard isEnabled else {
            hideOverlay(duration: 0.15)
            return
        }
        guard let info = note.userInfo,
              let endFrameValue = info[UIResponder.keyboardFrameEndUserInfoKey] as? NSValue else {
            return
        }
        let duration = (info[UIResponder.keyboardAnimationDurationUserInfoKey] as? NSNumber)?.doubleValue ?? 0.25
        let curveRaw = (info[UIResponder.keyboardAnimationCurveUserInfoKey] as? NSNumber)?.uintValue ?? 7

        guard let scene = foregroundWindowScene() else { return }
        let window = ensureOverlayWindow(for: scene)

        let screenEndFrame = endFrameValue.cgRectValue
        let localEndFrame = window.convert(screenEndFrame, from: nil)
        let overlap = max(0, window.bounds.height - localEndFrame.minY)
        let keyboardVisible = localEndFrame.height > 60 && overlap > 60

        guard keyboardVisible else {
            hideOverlay(duration: duration)
            return
        }

        window.isHidden = false
        bottomConstraint?.constant = -(overlap + 8)

        let options = UIView.AnimationOptions(rawValue: (curveRaw << 16) | UIView.AnimationOptions.beginFromCurrentState.rawValue)
        UIView.animate(withDuration: duration, delay: 0, options: options) {
            window.layoutIfNeeded()
            self.hideButton?.alpha = 1
        }
    }

    @objc private func keyboardWillHide(_ note: Notification) {
        let duration = (note.userInfo?[UIResponder.keyboardAnimationDurationUserInfoKey] as? NSNumber)?.doubleValue ?? 0.2
        hideOverlay(duration: duration)
    }

    @objc private func keyboardDidHide(_ note: Notification) {
        hideOverlay(duration: 0)
    }

    @objc private func dismissKeyboardTapped() {
        UIApplication.shared.sendAction(
            #selector(UIResponder.resignFirstResponder),
            to: nil,
            from: nil,
            for: nil
        )
        for scene in UIApplication.shared.connectedScenes {
            guard let windowScene = scene as? UIWindowScene else { continue }
            for window in windowScene.windows where window !== overlayWindow {
                window.endEditing(true)
            }
        }
    }

    private func hideOverlay(duration: Double) {
        guard let window = overlayWindow, let button = hideButton else { return }
        if duration <= 0 {
            button.alpha = 0
            window.isHidden = true
            return
        }
        UIView.animate(withDuration: duration, delay: 0, options: [.beginFromCurrentState]) {
            button.alpha = 0
        } completion: { _ in
            Task { @MainActor in
                if self.hideButton?.alpha == 0 {
                    self.overlayWindow?.isHidden = true
                }
            }
        }
    }

    private func foregroundWindowScene() -> UIWindowScene? {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        return scenes.first(where: { $0.activationState == .foregroundActive }) ?? scenes.first
    }

    private func ensureOverlayWindow(for scene: UIWindowScene) -> AWKeyboardPassThroughWindow {
        if let existing = overlayWindow, activeScene === scene {
            return existing
        }

        let window = AWKeyboardPassThroughWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.backgroundColor = .clear
        window.isHidden = true

        let rootVC = UIViewController()
        rootVC.view.backgroundColor = .clear
        window.rootViewController = rootVC

        var config = UIButton.Configuration.filled()
        config.title = "Hide"
        config.image = UIImage(systemName: "keyboard.chevron.compact.down")
        config.imagePadding = 5
        config.preferredSymbolConfigurationForImage = UIImage.SymbolConfiguration(pointSize: 13, weight: .semibold)
        config.cornerStyle = .capsule
        config.contentInsets = NSDirectionalEdgeInsets(top: 7, leading: 12, bottom: 7, trailing: 12)
        config.baseBackgroundColor = UIColor(red: 0.11, green: 0.13, blue: 0.18, alpha: 0.94)
        config.baseForegroundColor = UIColor(white: 0.96, alpha: 1.0)
        config.background.strokeColor = UIColor.white.withAlphaComponent(0.22)
        config.background.strokeWidth = 1
        config.titleTextAttributesTransformer = UIConfigurationTextAttributesTransformer { incoming in
            var out = incoming
            out.font = UIFont.systemFont(ofSize: 13, weight: .semibold)
            return out
        }

        let button = UIButton(configuration: config)
        button.translatesAutoresizingMaskIntoConstraints = false
        button.alpha = 0
        button.accessibilityLabel = "Hide keyboard"
        button.accessibilityIdentifier = "aw.keyboard.hide.button"
        button.layer.shadowColor = UIColor.black.cgColor
        button.layer.shadowOpacity = 0.35
        button.layer.shadowRadius = 6
        button.layer.shadowOffset = CGSize(width: 0, height: 2)
        button.addTarget(self, action: #selector(dismissKeyboardTapped), for: .touchUpInside)

        rootVC.view.addSubview(button)
        let bottom = button.bottomAnchor.constraint(equalTo: rootVC.view.bottomAnchor, constant: -8)
        NSLayoutConstraint.activate([
            button.trailingAnchor.constraint(equalTo: rootVC.view.safeAreaLayoutGuide.trailingAnchor, constant: -12),
            button.heightAnchor.constraint(greaterThanOrEqualToConstant: 34),
            bottom
        ])

        window.targetButton = button
        self.activeScene = scene
        self.overlayWindow = window
        self.hideButton = button
        self.bottomConstraint = bottom
        return window
    }
}

private struct AWKeyboardHideModifier: ViewModifier {
    func body(content: Content) -> some View {
        content.onAppear {
            AWKeyboardHideController.shared.install()
        }
    }
}

extension View {
    func awKeyboardHideToggle() -> some View {
        modifier(AWKeyboardHideModifier())
    }
}
#else
extension View {
    func awKeyboardHideToggle() -> some View {
        self
    }
}
#endif
