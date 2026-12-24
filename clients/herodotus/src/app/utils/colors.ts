interface RGBColor {
    r: number;
    g: number;
    b: number;
}

/**
 * Simple hash function to convert string to numeric seed
 * @param str - Input string
 * @returns Numeric hash
 */
function stringToSeed(str: string): number {
    let hash = 0;
    for (let i = 0; i < str.length; i++) {
        const char = str.charCodeAt(i);
        hash = ((hash << 5) - hash) + char;
        hash = hash & hash; // Convert to 32-bit integer
    }
    return Math.abs(hash);
}

/**
 * Seeded pseudo-random number generator
 */
class SeededRandom {
    private seed: number;

    constructor(seed: number) {
        this.seed = seed % 2147483647;
        if (this.seed <= 0) this.seed += 2147483646;
    }

    /**
     * Returns a pseudo-random number between 0 and 1
     */
    next(): number {
        this.seed = (this.seed * 16807) % 2147483647;
        return (this.seed - 1) / 2147483646;
    }
}

/**
 * Generic memoization function
 * @param fn - Function to memoize
 * @returns Memoized version of the function
 */
function memoize<T extends (...args: any[]) => any>(fn: T): T {
    const cache = new Map<string, ReturnType<T>>();

    return ((...args: Parameters<T>): ReturnType<T> => {
        const key = JSON.stringify(args);

        if (cache.has(key)) {
            return cache.get(key)!;
        }

        const result = fn(...args);
        cache.set(key, result);
        return result;
    }) as T;
}

/**
 * Generates a deterministic RGBA color in the blue/purple spectrum based on string seed
 * @param seed - String seed for deterministic generation
 * @param alphaRange - Optional tuple [min, max] for alpha values (default: [0.1, 1])
 * @returns RGBAColor object with r, g, b, a properties
 */
const generateBluePurpleRGBAImpl = (seed: string): RGBColor => {
    // Blue/purple spectrum characteristics:
    // - Low to medium red (0-150)
    // - Low green (0-100)
    // - High blue (150-255)

    const numericSeed = stringToSeed(seed);
    const rng = new SeededRandom(numericSeed);

    const r = Math.floor(rng.next() * 151); // 0-150
    const g = Math.floor(rng.next() * 101); // 0-100
    const b = Math.floor(rng.next() * 106) + 150; // 150-255

    return { r, g, b };
};

export const generateBluePurpleRGBA = memoize(generateBluePurpleRGBAImpl);

/**
 * Generates a deterministic blue color based on string seed
 * @param seed - String seed for deterministic generation
 * @returns RGBColor object with r, g, b properties
 */
const generateBlueRGBAImpl = (seed: string): RGBColor => {
    // Blue spectrum characteristics:
    // - Low red (0-80)
    // - Medium green (50-150)
    // - High blue (180-255)

    const numericSeed = stringToSeed(seed);
    const rng = new SeededRandom(numericSeed);

    const r = Math.floor(rng.next() * 81); // 0-80
    const g = Math.floor(rng.next() * 101) + 50; // 50-150
    const b = Math.floor(rng.next() * 76) + 180; // 180-255

    return { r, g, b };
};

export const generateBlueRGBA = memoize(generateBlueRGBAImpl);

/**
 * Converts RGBA color object to CSS rgba string
 * @param color - RGBAColor object
 * @returns CSS rgba string like "rgba(120, 45, 200, 0.8)"
 */
export function rgbaToString(color: RGBColor, a: number): string {
    return `rgba(${color.r}, ${color.g}, ${color.b}, ${Math.round(a * 100) / 100})`;
}
