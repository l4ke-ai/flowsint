import React, { createContext, useCallback, useEffect, useState } from 'react'
import { useLocation } from '@tanstack/react-router'
import { getStepsForRoute } from './tutorial-steps'

interface TutorialContextValue {
  startTutorial: () => void
  stopTutorial: () => void
  resetTutorial: () => void
  isRunning: boolean
}

export const TutorialContext = createContext<TutorialContextValue | null>(null)

const STORAGE_KEY = 'flowsint-tutorial-completed'

interface TutorialProviderProps {
  children: React.ReactNode
}

export function TutorialProvider({ children }: TutorialProviderProps) {
  const location = useLocation()
  const [run, setRun] = useState(false)

  const getCompletedRoutes = useCallback((): Set<string> => {
    try {
      const stored = localStorage.getItem(STORAGE_KEY)
      return stored ? new Set(JSON.parse(stored)) : new Set()
    } catch {
      return new Set()
    }
  }, [])

  const startTutorial = useCallback(() => {
    const currentPath = location.pathname
    const routeSteps = getStepsForRoute(currentPath)

    if (routeSteps.length > 0) {
      setRun(true)
    }
  }, [location.pathname])

  const stopTutorial = useCallback(() => {
    setRun(false)
  }, [])

  const resetTutorial = useCallback(() => {
    localStorage.removeItem(STORAGE_KEY)
    setRun(false)
  }, [])

  // Nothing shows the steps yet: <Joyride> was only a commented-out block here,
  // so this effect has no visible result.
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    const currentPath = location.pathname
    const routeSteps = getStepsForRoute(currentPath)

    if (routeSteps.length > 0) {
      const completed = getCompletedRoutes()

      if (!completed.has(currentPath)) {
        setTimeout(() => {
          setRun(true)
        }, 500)
      }
    } else {
      setRun(false)
    }
  }, [location.pathname, getCompletedRoutes])
  /* eslint-enable react-hooks/set-state-in-effect */

  const contextValue: TutorialContextValue = {
    startTutorial,
    stopTutorial,
    resetTutorial,
    isRunning: run
  }

  return <TutorialContext.Provider value={contextValue}>{children}</TutorialContext.Provider>
}
