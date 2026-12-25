import lockupDark from './sealanelog-lockup-dark.svg'
import lockupLight from './sealanelog-lockup-light.svg'
import markSmallDark from './sealanelog-mark-small-dark.svg'
import markSmallLight from './sealanelog-mark-small-light.svg'
import type { Theme } from '../utils/colourMode'

/** The kit's files for each ground: "dark" files sit on dark grounds, "light" files on light ones. */
export const logos: Record<Theme, { lockup: string; markSmall: string }> = {
  dark: { lockup: lockupDark, markSmall: markSmallDark },
  light: { lockup: lockupLight, markSmall: markSmallLight },
}
