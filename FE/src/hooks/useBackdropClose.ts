import { useRef, type MouseEvent, type PointerEvent } from 'react'

/**
 * Close a modal `<dialog>` when its backdrop is clicked, but not when a press starts inside the dialog and ends
 * outside it. A drag that selects text in an input (press in the field, release past the panel's edge) fires `click`
 * on the nearest common ancestor, which is the `<dialog>` itself, so checking only the click target closes the
 * dialog while the user is typing. Spread the result on the `<dialog>`: `<dialog {...useBackdropClose(onClose)}>`.
 */
export function useBackdropClose(onClose: () => void) {
  const pressedOnBackdrop = useRef(false)
  return {
    onPointerDown: (e: PointerEvent<HTMLElement>) => { pressedOnBackdrop.current = e.target === e.currentTarget },
    onClick: (e: MouseEvent<HTMLElement>) => {
      const fromBackdrop = pressedOnBackdrop.current
      pressedOnBackdrop.current = false
      if (fromBackdrop && e.target === e.currentTarget) onClose()
    },
  }
}
