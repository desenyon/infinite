# Top-edge controls

1. Place the compact control at the physical top of the screen. The custom panel opts out of title-bar repositioning. Other windows retain AppKit constraints.
2. Measure the menu bar on each screen. Respect compact and large menu bars and use a 28-point handle when the menu bar is hidden.
3. Center the notch on the physical display even if a side Dock makes the usable work area asymmetric.
4. Measure the camera exclusion using both auxiliary areas. Put the microphone and infinity to the left of it and the window stack to the right. Neither button spans the camera.
5. Use even widths on high-density displays to avoid the half-point drift seen in the first cross-display test.
6. Keep the control visible above the open session list. Move the list to its own bounded panel so the rest of the menu bar remains available.
7. Right-click the notch or the menu bar icon to pin it to a display. Choose **Follow Pointer** to resume handoff. Disconnecting that display clears the pin.
8. Use **Hide Notch** when long application menus need the space. The preference survives relaunch. The menu bar icon can still open sessions and bring the notch back.
9. Separate listening from microphone readiness. The mic indicator uses the armed state. A blue dot signals activity and an amber dot signals pending review.
10. Constrain the compact counter to 99+ and expose the full number to VoiceOver. Buttons use the full height of the control and expose separate labels for speech and windows.

## Checks

`monitorHandoff` compares actual AppKit panel frames with the physical bounds of each attached screen. `topEdgeFollowsMenuHeightAndPhysicalCenter` covers 24 combinations including a hidden bar and a left-hand Dock. `topEdgeCameraClearance` checks a 185-point cutout. `shelfPinAndVisibility` checks pinning, hiding and reopening. These cover geometry and state. Menu crowding depends on each app and the installed menu extras.
