import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator, Animated, AppState, Image, Linking, Modal, PanResponder, Platform, Pressable,
  ScrollView, StatusBar, StyleSheet, Text, TextInput, useWindowDimensions, View,
} from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import { LinearGradient } from 'expo-linear-gradient';
import createIconSet from '@expo/vector-icons/createIconSet';
import FeatherGlyphs from '@expo/vector-icons/build/vendor/react-native-vector-icons/glyphmaps/Feather.json';
import { AccessError, Action, apiForUser, Movie, MovieSearch, poster, Preferences, State } from './src/api';
import type { Session } from '@supabase/auth-js';
import { authClient, restoreSignIn, signInWithGoogle, signOut } from './src/auth';

const C = { bg: '#101113', panel: '#191a1e', line: '#2a2b30', text: '#f4f2ed', muted: '#929297', accent: '#d9fb78', pink: '#f39ba8' };
declare function require(path: string): number;
// Keep the font in a public asset path: hardened static servers reject .pnpm paths.
const Feather = createIconSet(FeatherGlyphs, 'FrameFeather', require('./assets/Feather.ttf'));
type IconName = React.ComponentProps<typeof Feather>['name'];
type Tab = 'discover' | 'watchlist' | 'taste';
type ListFilter = 'all' | 'mine' | 'others' | 'watched';
type SearchDeck = { query: string; result?: MovieSearch; error?: string };

function movieMeta(movie: Movie, withRuntime = false) {
  const runtime = withRuntime && movie.runtime ? `${Math.floor(movie.runtime / 60)}h ${movie.runtime % 60}m` : null;
  return [movie.year, runtime, movie.genres.slice(0, withRuntime ? 2 : 1).join(' / ')].filter(Boolean).join('   ·   ');
}

function ratingText(movie: Movie) {
  return movie.source === 'screenward' ? String(movie.rating) : movie.rating.toFixed(1);
}
function Icon({ name, size = 20, color = C.muted }: { name: IconName; size?: number; color?: string }) { return <Feather name={name} size={size} color={color} />; }
function Button({ label, onPress, icon, primary = false, disabled = false, small = false }: { label: string; onPress: () => void; icon?: IconName; primary?: boolean; disabled?: boolean; small?: boolean }) {
  return <Pressable accessibilityRole="button" accessibilityLabel={label} disabled={disabled} onPress={onPress} style={({ pressed }) => [s.button, primary && s.primaryButton, small && { paddingVertical: 10 }, pressed && { opacity: .8 }, disabled && { opacity: .35 }]}>
    {icon && <Icon name={icon} size={16} color={primary ? C.bg : C.text} />}<Text style={[s.buttonText, primary && { color: C.bg }]}>{label}</Text>
  </Pressable>;
}
function Chip({ text, selected = false, onPress }: { text: string; selected?: boolean; onPress?: () => void }) {
  return <Pressable accessibilityRole={onPress ? 'button' : 'text'} accessibilityState={{ selected }} onPress={onPress} style={[s.chip, selected && s.chipSelected]}><Text style={[s.chipText, selected && { color: C.accent }]}>{text}</Text>{selected && onPress && <Icon name="check" size={12} color={C.accent} />}</Pressable>;
}
function Artwork({ movie, style }: { movie: Movie; style?: React.ComponentProps<typeof View>['style'] }) {
  const [failed, setFailed] = useState(false);
  return <View style={[{ backgroundColor: movie.color, overflow: 'hidden' }, style]}>
    {movie.poster && !failed ? <Image source={{ uri: poster(movie) }} style={StyleSheet.absoluteFill} resizeMode="cover" onError={() => setFailed(true)} /> : <View style={s.artFallback}><Icon name="film" size={42} color="#ffffff99" /><Text style={s.fallbackTitle}>{movie.title}</Text></View>}
  </View>;
}

export default function App() { return <SafeAreaProvider><AuthGate /></SafeAreaProvider>; }

function AuthGate() {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    let cleanup: (() => void) | undefined;
    try {
      const auth = authClient();
      const subscription = auth.onAuthStateChange((_event, next) => { if (active) setSession(next); });
      const onAppState = (status: string) => {
        if (status === 'active') void auth.startAutoRefresh();
        else void auth.stopAutoRefresh();
      };
      const listener = Platform.OS === 'web' ? undefined : AppState.addEventListener('change', onAppState);
      if (listener) onAppState(AppState.currentState);
      cleanup = () => { subscription.data.subscription.unsubscribe(); listener?.remove(); };
      void restoreSignIn().catch(e => { if (active) setError(e.message); })
        .finally(() => { if (active) setLoading(false); });
    } catch (e) { setError((e as Error).message); setLoading(false); }
    return () => { active = false; cleanup?.(); };
  }, []);
  const login = async () => {
    setError(''); setBusy(true);
    try { await signInWithGoogle(); } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  if (!loading && session) return <Frame key={session.user.id} userId={session.user.id} email={session.user.email} />;
  return <SafeAreaView style={s.root}><View style={[s.center, { padding: 24 }]}>
    <View style={s.brandMark}><Icon name="aperture" color={C.bg} size={25} /></View>
    <Text style={s.brandText}>frame<Text style={{ color: C.accent }}>.</Text></Text>
    {loading ? <ActivityIndicator accessibilityLabel="Checking sign-in" color={C.accent} /> : <>
      <Text style={s.sectionTitle}>Sign in to Frame</Text>
      <Text style={[s.muted, { textAlign: 'center', maxWidth: 380 }]}>Other Frame members can see the films you save. Your watched history and passes stay private.</Text>
      {!!error && <Text accessibilityRole="alert" style={[s.smallMuted, { color: C.pink, textAlign: 'center' }]}>{error}</Text>}
      <Button primary label="Continue with Google" onPress={() => void login()} disabled={busy} />
    </>}
  </View></SafeAreaView>;
}

function useOtherWatchlists(enabled: boolean, load: () => Promise<Movie[]>, onAccessError: (e: AccessError) => void) {
  const [movies, setMovies] = useState<Movie[] | null>(null);
  const [status, setStatus] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    setStatus('loading');
    if (!enabled) {
      setMovies(null);
      return;
    }
    let active = true;
    void load().then(result => {
      if (!active) return;
      setMovies(result);
      setStatus('ready');
    }).catch(e => {
      if (!active) return;
      setMovies(null);
      if (e instanceof AccessError) onAccessError(e);
      else setStatus('failed');
    });
    return () => { active = false; };
  }, [enabled, load, onAccessError, revision]);
  return { movies: movies ?? [], loading: status === 'loading', failed: status === 'failed', reload: () => setRevision(value => value + 1) };
}

function Frame({ userId, email }: { userId: string; email?: string }) {
  const api = useMemo(() => apiForUser(userId), [userId]);
  const { width, height } = useWindowDimensions();
  const desktop = width >= 1050;
  const [tab, setTab] = useState<Tab>('discover');
  const [accessStatus, setAccessStatus] = useState<number>();
  const [state, setState] = useState<State | null>(null);
  const [recommendations, setRecommendations] = useState<Movie[]>([]);
  const [query, setQuery] = useState('');
  const [searchDeck, setSearchDeck] = useState<SearchDeck | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const [error, setError] = useState('');
  const [toast, setToast] = useState('');
  const [details, setDetails] = useState<Movie | null>(null);
  const [filters, setFilters] = useState(false);
  const [listFilter, setListFilter] = useState<ListFilter>('all');
  const [search, setSearch] = useState('');
  const position = useRef(new Animated.ValueXY()).current;
  const voted = new Set(state?.votes.map(v => v.movie.id));
  const movies = searchDeck ? (searchDeck.result?.movies ?? []).filter(m => !voted.has(m.id)) : recommendations;
  const movie = movies[0];
  const searching = !!searchDeck && !searchDeck.result && !searchDeck.error;
  const likes = state?.votes.filter(v => v.action === 'like') ?? [];
  const watched = state?.votes.filter(v => v.action === 'watched') ?? [];

  const showError = useCallback((e: unknown) => {
    setError((e as Error).message);
    if (e instanceof AccessError) {
      setAccessStatus(e.status); setState(null); setRecommendations([]);
      setDetails(null); setFilters(false); setSearchDeck(null);
    }
  }, []);
  const others = useOtherWatchlists(tab === 'watchlist' && !!state, api.otherWatchlists, showError);
  const detailAction = state?.votes.find(v => v.movie.id === details?.id)?.action;
  const savedByOthers = tab === 'watchlist' && details && others.movies.some(m => m.id === details.id);
  const refresh = useCallback(async (bringBack?: number) => {
    const [nextState, nextMovies] = await Promise.all([api.state(), api.recommendations()]);
    if (bringBack) nextMovies.sort((a, b) => a.id === bringBack ? -1 : b.id === bringBack ? 1 : 0);
    setState(nextState); setRecommendations(nextMovies);
  }, [api]);
  const boot = useCallback(async () => {
    setLoading(true); setError(''); setAccessStatus(undefined);
    try { await refresh(); } catch (e) { showError(e); }
    finally { setLoading(false); }
  }, [refresh, showError]);
  useEffect(() => { void boot(); }, [boot]);
  useEffect(() => { if (toast) { const timer = setTimeout(() => setToast(''), 3300); return () => clearTimeout(timer); } }, [toast]);

  const perform = async (task: () => Promise<void>) => {
    if (lock.current) return;
    lock.current = true; setBusy(true); setError('');
    try { await task(); } catch (e) { showError(e); }
    finally { lock.current = false; setBusy(false); position.setValue({ x: 0, y: 0 }); }
  };
  const findFilms = () => {
    const submitted = query.trim();
    if (!submitted) return;
    void perform(async () => {
      setSearchDeck({ query: submitted });
      try {
        const result = await api.searchMovies(submitted);
        setSearchDeck({ query: submitted, result });
      } catch (e) {
        if (e instanceof AccessError) throw e;
        setSearchDeck({ query: submitted, error: (e as Error).message });
      }
    });
  };
  const closeSearch = () => { setSearchDeck(null); setQuery(''); };
  const vote = (action: Action, target = movie) => {
    if (!target) return;
    void perform(async () => {
      await api.vote(target, action);
      if (!details && tab === 'discover') await new Promise<void>(resolve => Animated.timing(position, { toValue: { x: action === 'pass' ? -500 : action === 'like' ? 500 : 0, y: action === 'watched' ? -80 : 25 }, duration: 180, useNativeDriver: true }).start(() => resolve()));
      await refresh();
      setDetails(null);
      setToast(action === 'like' ? `${target.title} added to your watchlist` : action === 'watched' ? `${target.title} marked as watched`
        : tab === 'watchlist' ? `${target.title} removed from your watchlist` : 'Passed. The next great film is waiting.');
    });
  };
  const undo = () => void perform(async () => { const result = await api.undo(); await refresh(result.movie_id); setToast('Last choice undone'); });
  const callbacks = useRef({ vote, busy }); callbacks.current = { vote, busy };
  const pan = useRef(PanResponder.create({
    onMoveShouldSetPanResponder: (_, g) => !callbacks.current.busy && Math.abs(g.dx) > 12 && Math.abs(g.dx) > Math.abs(g.dy),
    onPanResponderMove: (_, g) => { position.setValue({ x: g.dx, y: g.dy * .12 }); },
    onPanResponderRelease: (_, g) => { if (Math.abs(g.dx) > 95) callbacks.current.vote(g.dx > 0 ? 'like' : 'pass'); else Animated.spring(position, { toValue: { x: 0, y: 0 }, useNativeDriver: true }).start(); },
    onPanResponderTerminate: () => Animated.spring(position, { toValue: { x: 0, y: 0 }, useNativeDriver: true }).start(),
  })).current;
  useEffect(() => {
    if (Platform.OS !== 'web') return;
    const handler = (event: KeyboardEvent) => {
      if (tab !== 'discover' || filters || details || busy || ['INPUT', 'TEXTAREA', 'BUTTON'].includes((event.target as HTMLElement)?.tagName)) return;
      if (movie && event.key === 'ArrowLeft') { event.preventDefault(); vote('pass'); }
      if (movie && event.key === 'ArrowRight') { event.preventDefault(); vote('like'); }
      if (event.key.toLowerCase() === 'z' && state?.can_undo) undo();
    };
    window.addEventListener('keydown', handler); return () => window.removeEventListener('keydown', handler);
  });

  const savePreferences = (preferences: Preferences) => void perform(async () => { await api.preferences(preferences); await refresh(); setFilters(false); setToast('Your picks, a little more you.'); });
  const quickGenre = (genre: string) => { if (!state) return; savePreferences({ ...state.preferences, genres: state.preferences.genres.includes(genre) ? [] : [genre] }); };
  const nav = (compact = false) => <View style={compact ? s.mobileNav : s.nav}>
    {([{ id: 'discover', label: 'Discover', icon: 'compass' }, { id: 'watchlist', label: 'Watchlist', icon: 'bookmark' }, { id: 'taste', label: 'Your taste', icon: 'sliders' }] as const).map(item => <Pressable key={item.id} accessibilityRole="tab" accessibilityState={{ selected: tab === item.id }} onPress={() => setTab(item.id)} style={[compact ? s.mobileNavItem : s.navItem, tab === item.id && (compact ? {} : s.navSelected)]}>
      <Icon name={item.icon} size={compact ? 22 : 19} color={tab === item.id ? C.accent : C.muted} /><Text style={[compact ? s.mobileNavLabel : s.navLabel, tab === item.id && { color: C.accent }]}>{item.label}</Text>
      {!compact && item.id === 'watchlist' && <View style={s.count} accessibilityLabel={`${likes.length} saved by you`}>
        <Icon name="user" size={11} /><Text style={s.countText}>{likes.length}</Text>
      </View>}
    </Pressable>)}
  </View>;

  return <SafeAreaView style={s.root}><StatusBar barStyle="light-content" backgroundColor={C.bg} /><View style={s.shell}>
    {desktop && <View style={s.sidebar}>
      <View style={s.brand}><View style={s.brandMark}><Icon name="aperture" color={C.bg} size={25} /></View><Text style={s.brandText}>frame<Text style={{ color: C.accent }}>.</Text></Text></View>
      <Text style={s.navCaption}>YOUR LITTLE CINEMA</Text>{nav()}
      <View style={s.comingNext}><View style={s.row}><Icon name="users" size={19} color={C.accent} /><Text style={s.comingLabel}>Better together</Text></View><Text style={s.comingText}>Look for films you and other members saved in Watchlist.</Text><SavedByBadge mine /></View>
      <View style={{ flex: 1 }} /><View style={s.profile}><View style={s.avatar}><Icon name="user" color={C.accent} size={19} /></View><View style={{ flex: 1 }}><Text numberOfLines={1} style={s.profileName}>{email ?? 'Google account'}</Text><Text style={s.smallMuted}>Personal movie profile</Text></View></View>
    </View>}
    <View style={s.main}>
      <View style={[s.topbar, !desktop && { paddingHorizontal: 20 }]}>{desktop ? <View style={s.row}><Text style={s.topbarTitle}>{tab === 'discover' ? 'Discover' : tab === 'watchlist' ? 'Watchlist' : 'Your taste'}</Text><Text style={s.topbarSlash}>/</Text><Text style={s.smallMuted}>A little less searching. A lot more watching.</Text></View> : <View style={s.row}><Icon name="aperture" color={C.accent} size={27} /><Text style={[s.brandText, { fontSize: 26 }]}>frame.</Text></View>}<Button small label="Sign out" icon="log-out" disabled={busy} onPress={() => void perform(signOut)} /></View>
      {loading ? <View style={s.center}><ActivityIndicator color={C.accent} size="large" /><Text style={s.muted}>Setting the scene…</Text></View> : !state ? <View style={s.center}><Icon name={accessStatus ? "lock" : "wifi-off"} size={36} /><Text style={s.sectionTitle}>{accessStatus === 403 ? "Access pending" : accessStatus === 401 ? "Sign in again" : "Couldn't load your cinema"}</Text><Text style={[s.muted, { maxWidth: 400, textAlign: 'center' }]}>{error}</Text><Button label="Try again" primary onPress={() => void boot()} /></View> : <>
        {!!error && <View accessibilityRole="alert" style={s.errorBanner}><Icon name="alert-circle" color={C.pink} /><Text style={[s.smallMuted, { flex: 1, color: C.pink }]}>{error}</Text><Pressable accessibilityLabel="Dismiss error" onPress={() => setError('')}><Icon name="x" /></Pressable></View>}
        <ScrollView key={tab} keyboardShouldPersistTaps="handled" contentContainerStyle={[s.content, !desktop && { padding: 20 }]}>
          {tab === 'discover' && <>
            <View style={s.pageHeading}><View style={{ flex: 1, minWidth: 220 }}><View style={s.row}><View style={s.tinyLine} /><Text style={s.eyebrow}>THE EVENING EDIT</Text></View><Text style={[s.heading, !desktop && { fontSize: 30 }]}>Find your next favourite movie<Text style={{ color: C.accent }}>.</Text></Text><Text style={s.muted}>Good films. Gut feelings. One swipe away.</Text></View>{!searchDeck && <View style={desktop ? {} : { marginTop: 12 }}><Button label="Filters" icon="sliders" small onPress={() => setFilters(true)} /></View>}</View>
            <View style={s.filmSearch}>
              <View style={[s.searchBox, { flex: 1 }]}>
                <Icon name="search" size={18} />
                <TextInput accessibilityLabel="Describe the movies you want to find" placeholder="Polish films from 2025 rated above 7…" placeholderTextColor={C.muted}
                  value={query} onChangeText={setQuery} maxLength={500} returnKeyType="search" onSubmitEditing={findFilms}
                  style={[s.searchInput, { flex: 1, minWidth: 0 }]} />
              </View>
              <Button label="Search films" primary disabled={busy || !query.trim()} onPress={findFilms} />
            </View>
            {searchDeck && <View style={s.searchSummary}>
              <View style={{ flex: 1 }}><Text style={s.panelTitle}>{searchDeck.query}</Text>
                {!!searchDeck.result && <Text accessibilityLiveRegion="polite" style={s.panelDescription}>
                  {[...searchDeck.result.filters, `${movies.length} to explore`].join('   ·   ')}
                </Text>}
              </View>
              <Button label="Back to picks" small disabled={busy} onPress={closeSearch} />
            </View>}
            <View style={[s.discovery, !desktop && { flexDirection: 'column', gap: 30 }]}>
              <View style={s.deckColumn}>
                <View style={[s.deck, { width: Math.min(desktop ? 400 : width - 48, 420), height: desktop ? Math.min(510, Math.max(390, height - 345)) : Math.min(460, Math.max(300, height - 450)) }]}>
                  {movie ? <><View style={[s.ghostCard, { transform: [{ rotate: '3deg' }] }]} /><View style={[s.ghostCard, { transform: [{ rotate: '-2deg' }], backgroundColor: '#272a28' }]} />
                    <Animated.View {...pan.panHandlers} style={[s.movieCard, { transform: [{ translateX: position.x }, { translateY: position.y }, { rotate: position.x.interpolate({ inputRange: [-300, 0, 300], outputRange: ['-14deg', '0deg', '14deg'] }) }] }]}>
                      <Artwork key={movie.id} movie={movie} style={StyleSheet.absoluteFill} />
                      <LinearGradient colors={['#00000022', '#00000000', '#10111344', '#101113f5']} locations={[0, .35, .52, 1]} style={StyleSheet.absoluteFill} />
                      <View style={s.cardTop}><View style={s.forYouPill}><Icon name="zap" size={12} color={C.accent} /><Text style={s.forYouText}>{searchDeck ? 'SCREENWARD' : 'PICKED FOR YOU'}</Text></View><View style={s.rating}><Icon name="star" size={13} color={C.accent} /><Text style={s.ratingText}>{ratingText(movie)}</Text></View></View>
                      <Animated.View pointerEvents="none" style={[s.swipeStamp, { left: 25, borderColor: C.accent, opacity: position.x.interpolate({ inputRange: [0, 90], outputRange: [0, 1], extrapolate: 'clamp' }), transform: [{ rotate: '-14deg' }] }]}><Text style={[s.stampText, { color: C.accent }]}>WATCH IT</Text></Animated.View>
                      <Animated.View pointerEvents="none" style={[s.swipeStamp, { right: 25, borderColor: C.pink, opacity: position.x.interpolate({ inputRange: [-90, 0], outputRange: [1, 0], extrapolate: 'clamp' }), transform: [{ rotate: '14deg' }] }]}><Text style={[s.stampText, { color: C.pink }]}>PASS</Text></Animated.View>
                      <View style={s.cardBottom}>{!!movie.reason && <Text style={s.cardReason}><Icon name="star" size={12} color={C.accent} /> {movie.reason}</Text>}<Text style={[s.movieTitle, movie.title.length > 25 && { fontSize: 30 }]}>{movie.title}</Text><Text style={s.movieMeta}>{movieMeta(movie, true)}</Text><View style={s.cardDivider} /><View style={s.cardFooter}><Text numberOfLines={1} style={s.director}>{movie.director ? `A film by ${movie.director}` : ''}</Text><Pressable accessibilityRole="button" accessibilityLabel={`Details about ${movie.title}`} onPress={() => setDetails(movie)} style={s.infoButton}><Icon name="info" size={21} color={C.text} /></Pressable></View></View>
                    </Animated.View></> : searchDeck ? <View style={s.emptyDeck}>
                      {searching ? <><ActivityIndicator size="large" color={C.accent} /><Text style={s.muted}>Searching for films…</Text></>
                        : searchDeck.error ? <><Icon name="alert-circle" size={30} color={C.pink} /><Text accessibilityRole="alert" style={s.emptySearchText}>{searchDeck.error}</Text></>
                        : <><Icon name="film" size={30} color={C.accent} /><Text style={s.sectionTitle}>{searchDeck.result?.movies.length ? 'All caught up.' : 'No films found.'}</Text>
                          <Text style={s.emptySearchText}>{searchDeck.result?.movies.length ? 'You’ve already rated these films.' : 'Try a different year, genre or rating.'}</Text></>}
                    </View> : <View style={s.emptyDeck}><View style={s.emptyIcon}><Icon name="check" size={35} color={C.accent} /></View><Text style={s.sectionTitle}>That's a wrap.</Text><Text style={[s.muted, { textAlign: 'center' }]}>{state.preferences.genres.length || state.preferences.min_rating > 0 || state.preferences.max_runtime < 240 ? 'No more films fit these filters. Try opening up your options.' : 'You’ve explored this collection. Revisit your passes or pick something from your watchlist.'}</Text><Button label="Adjust filters" icon="sliders" onPress={() => setFilters(true)} /><Button label="Revisit passed films" disabled={busy || !state.votes.some(v => v.action === 'pass')} onPress={() => void perform(async () => { await api.resetPasses(); await refresh(); })} /></View>}
                </View>
                <View style={s.actions}>
                  <ActionButton icon="rotate-ccw" label="Undo" color="#bdada0" onPress={undo} disabled={busy || !state.can_undo} />
                  <ActionButton icon="x" label="Pass" color={C.pink} large onPress={() => vote('pass')} disabled={busy || !movie} />
                  <ActionButton icon="heart" label="Watch it" color={C.bg} fill={C.accent} large onPress={() => vote('like')} disabled={busy || !movie} />
                  <ActionButton icon="check" label="Seen it" color="#aebdff" onPress={() => vote('watched')} disabled={busy || !movie} />
                </View>
                {desktop && <View style={[s.row, { justifyContent: 'center', marginTop: 19 }]}><Text style={s.key}>←</Text><Text style={s.hint}>pass</Text><Text style={[s.key, { marginLeft: 12 }]}>→</Text><Text style={s.hint}>watch it</Text><Text style={[s.key, { marginLeft: 12 }]}>Z</Text><Text style={s.hint}>undo</Text></View>}
              </View>
              <View style={[s.rightColumn, !desktop && { width: '100%', maxWidth: 520, alignSelf: 'center' }]}>
                {!searchDeck && <View style={s.tasteCard}><View style={s.row}><Icon name="sliders" size={17} color={C.accent} /><Text style={s.panelTitle}>Tonight's mood</Text></View><Text style={s.panelDescription}>Follow a feeling. We'll find the film.</Text><View style={s.chips}>{['Sci-Fi', 'Comedy', 'Thriller', 'Romance', 'Adventure', 'Animation'].map(g => <Chip key={g} text={g} selected={state.preferences.genres.includes(g)} onPress={busy ? undefined : () => quickGenre(g)} />)}</View><Pressable accessibilityRole="button" onPress={() => setFilters(true)} style={[s.row, { marginTop: 23 }]}><Text style={s.accentLink}>Fine-tune your picks</Text><Icon name="arrow-up-right" size={15} color={C.accent} /></Pressable></View>}
                {(!searchDeck || movies.length > 1) && <View style={s.nextSection}><View style={[s.row, { justifyContent: 'space-between' }]}><Text style={s.panelTitle}>Coming up</Text><Text style={s.smallMuted}>{Math.max(0, movies.length - 1)} more</Text></View>{movies.slice(1, 4).map(next => <Pressable key={next.id} accessibilityRole="button" accessibilityLabel={`Preview ${next.title}`} onPress={() => setDetails(next)} style={s.nextMovie}><Artwork movie={next} style={s.miniPoster} /><View style={{ flex: 1 }}><Text numberOfLines={2} style={s.nextTitle}>{next.title}</Text><Text style={s.nextMeta}>{movieMeta(next)}</Text></View><Icon name="chevron-right" size={16} /></Pressable>)}{!searchDeck && movies.length < 2 && <Text style={s.panelDescription}>A fresh mood might reveal something new.</Text>}</View>}
                {!searchDeck && <View style={s.tasteNote}><Icon name="heart" size={17} color={C.muted} /><Text style={s.noteText}>Every like helps us get to know your kind of cinema.</Text></View>}
              </View>
            </View>
          </>}
          {tab === 'watchlist' && <Watchlist
            mine={likes.map(v => v.movie)} watched={watched.map(v => v.movie)} others={others}
            filter={listFilter} onFilter={setListFilter} search={search} onSearch={setSearch}
            onDetails={setDetails} onDiscover={() => setTab('discover')}
          />}
          {tab === 'taste' && <>
            <View style={s.pageHeading}><View style={{ flex: 1, minWidth: 220 }}><Text style={s.eyebrow}>UNIQUELY YOURS</Text><Text style={s.heading}>Your kind of cinema<Text style={{ color: C.accent }}>.</Text></Text><Text style={s.muted}>A few little preferences. Better movie nights.</Text></View></View>
            <View style={s.statsRow}>{[{ label: 'On your watchlist', value: likes.length, icon: 'heart' }, { label: 'Already watched', value: watched.length, icon: 'check-circle' }, { label: 'Films discovered', value: state.votes.length, icon: 'compass' }].map(stat => <View key={stat.label} style={s.stat}><Icon name={stat.icon as IconName} color={C.accent} /><Text style={s.statValue}>{stat.value}</Text><Text style={s.smallMuted}>{stat.label}</Text></View>)}</View>
            <View style={s.preferencesPanel}><PreferenceForm preferences={state.preferences} genres={state.genres} busy={busy} onSave={savePreferences} /></View>
            <View style={s.deviceNote}><Icon name="user" size={22} /><View style={{ flex: 1 }}><Text style={s.panelTitle}>Your movie profile</Text><Text style={s.panelDescription}>Your watchlist, passes and preferences are saved to your account. Sign in with the same account on any device to pick up where you left off.</Text></View></View>
            <Button label="Revisit passed films" icon="rotate-ccw" disabled={busy || !state.votes.some(v => v.action === 'pass')} onPress={() => void perform(async () => { await api.resetPasses(); await refresh(); setToast('Passed films are back in Discover.'); })} />
          </>}
          <View style={s.footer}><View style={s.row}><Icon name="aperture" size={14} color={C.muted} /><Text style={s.footerText}>A little movie magic, every day.</Text></View><Pressable accessibilityRole="link" onPress={() => void Linking.openURL('https://www.themoviedb.org')}><Text style={s.footerText}>Movie data and artwork by TMDB ↗</Text></Pressable></View>
          {tab === 'taste' && <Text style={[s.footerText, { marginTop: 12 }]}>This product uses the TMDB API but is not endorsed or certified by TMDB. Catalogue ratings are sample editorial data.</Text>}
        </ScrollView>
      </>}
      {!desktop && nav(true)}
    </View>
  </View>
  {!!toast && <View pointerEvents="none" accessibilityLiveRegion="polite" style={[s.toast, !desktop && { bottom: 90 }]}><Icon name="check-circle" size={18} color={C.accent} /><Text style={s.toastText}>{toast}</Text></View>}
  <Modal visible={filters} transparent animationType="fade" onRequestClose={() => setFilters(false)}><View style={s.modalBackdrop}><View style={s.modalPanel}><View style={s.modalHeader}><Text style={s.sectionTitle}>Set the scene</Text><Pressable accessibilityRole="button" accessibilityLabel="Close filters" onPress={() => setFilters(false)} style={s.closeButton}><Icon name="x" color={C.text} /></Pressable></View><ScrollView>{state && <PreferenceForm preferences={state.preferences} genres={state.genres} busy={busy} onSave={savePreferences} />}</ScrollView></View></View></Modal>
  <Modal visible={!!details} transparent animationType="fade" onRequestClose={() => setDetails(null)}><View style={s.modalBackdrop}>{details && <View style={[s.modalPanel, { padding: 0 }]}><ScrollView><View style={s.detailHero}><Artwork key={details.id} movie={details} style={StyleSheet.absoluteFill} /><LinearGradient colors={['transparent', C.panel]} style={StyleSheet.absoluteFill} /><Pressable accessibilityRole="button" accessibilityLabel="Close movie details" onPress={() => setDetails(null)} style={[s.closeButton, s.detailClose]}><Icon name="x" color={C.text} /></Pressable><View style={s.detailHeroText}><Text style={s.detailTitle}>{details.title}</Text><Text style={s.movieMeta}>{[details.year, details.runtime && `${details.runtime} min`, `★ ${ratingText(details)}`].filter(Boolean).join('  ·  ')}</Text></View></View>
    <View style={s.detailBody}>
      {savedByOthers && <View style={{ marginBottom: 15 }}><SavedByBadge mine={detailAction === 'like'} /></View>}
      <View style={s.chips}>{details.genres.map(g => <Chip key={g} text={g} />)}</View>{!!details.tagline && <Text style={s.tagline}>{details.tagline}</Text>}<Text style={s.overview}>{details.overview}</Text>{!!details.director && <><Text style={s.detailLabel}>DIRECTOR</Text><Text style={s.detailValue}>{details.director}</Text></>}{!!details.cast && <><Text style={s.detailLabel}>STARRING</Text><Text style={s.detailValue}>{details.cast}</Text></>}
      <View style={[s.row, { marginTop: 26, flexWrap: 'wrap' }]}>
        <Button label={detailAction === 'like' ? 'Saved to watchlist' : 'Add to watchlist'} icon="heart" primary disabled={busy || detailAction === 'like'} onPress={() => vote('like', details)} />
        <Button label={detailAction === 'watched' ? 'Already watched' : 'Seen it'} icon="check" disabled={busy || detailAction === 'watched'} onPress={() => vote('watched', details)} />
      </View>
      {detailAction === 'like' && <Pressable accessibilityRole="button" disabled={busy} onPress={() => vote('pass', details)} style={{ marginTop: 20 }}>
        <Text style={s.smallMuted}>Remove from my watchlist</Text>
      </Pressable>}
      {!!error && <Text accessibilityRole="alert" style={{ color: C.pink, marginTop: 15 }}>{error}</Text>}
    </View>
  </ScrollView></View>}</View></Modal>
  </SafeAreaView>;
}

function savedByLabel(mine: boolean) {
  return mine ? 'You + others' : 'Saved by others';
}

function SavedByBadge({ mine }: { mine: boolean }) {
  return <View style={[s.savedBadge, { backgroundColor: mine ? C.accent : '#bdcaff' }]}>
    <Icon name={mine ? 'heart' : 'users'} size={13} color={C.bg} />
    <Text style={s.savedBadgeText}>{savedByLabel(mine)}</Text>
  </View>;
}

function Watchlist({ mine, watched, others, filter, onFilter, search, onSearch, onDetails, onDiscover }: {
  mine: Movie[]; watched: Movie[]; others: ReturnType<typeof useOtherWatchlists>;
  filter: ListFilter; onFilter: (filter: ListFilter) => void; search: string; onSearch: (value: string) => void;
  onDetails: (movie: Movie) => void; onDiscover: () => void;
}) {
  const { width } = useWindowDimensions();
  const compact = width < 720;
  const mineIds = new Set(mine.map(m => m.id));
  const otherIds = new Set(others.movies.map(m => m.id));
  const all = [...mine, ...others.movies.filter(m => !mineIds.has(m.id))];
  const lists = { all, mine, others: others.movies, watched };
  const query = search.trim().toLowerCase();
  const films = lists[filter].filter(m => m.title.toLowerCase().includes(query));
  const includesOthers = filter === 'all' || filter === 'others';
  const filters = [
    { id: 'all', label: 'All saved' }, { id: 'mine', label: 'Mine' },
    { id: 'others', label: 'Others' }, { id: 'watched', label: 'Watched' },
  ] as const;

  return <>
    <View style={s.pageHeading}>
      <View style={{ flex: 1 }}>
        <Text style={s.eyebrow}>SAVED FOR A GOOD NIGHT</Text>
        <Text style={[s.heading, compact && { fontSize: 30 }]}>Watchlist<Text style={{ color: C.accent }}>.</Text></Text>
        <Text style={s.muted}>See what you and other members want to watch. Your watched history is private.</Text>
      </View>
    </View>
    <View style={s.listTools}>
      <View style={[s.listFilters, compact && { width: '100%' }]}>
        {filters.map(({ id, label }) => {
          const selected = filter === id;
          const pending = (id === 'others' || id === 'all') && (others.loading || others.failed);
          return <Pressable key={id} accessibilityRole="button" accessibilityState={{ selected }} onPress={() => onFilter(id)}
            style={[s.listFilter, compact && s.compactFilter, selected && s.chipSelected]}>
            <Text style={[s.filterLabel, selected && { color: C.accent }]}>{label}</Text>
            <Text style={[s.filterCount, selected && { color: C.accent }]}>{pending ? '–' : lists[id].length}</Text>
          </Pressable>;
        })}
      </View>
      <View style={[s.row, compact && { width: '100%' }]}>
        <View style={[s.searchBox, compact && { flex: 1 }]}>
          <Icon name="search" size={17} />
          <TextInput accessibilityLabel="Search watchlist" placeholder="Find a film…" placeholderTextColor={C.muted}
            value={search} onChangeText={onSearch} style={[s.searchInput, compact && { flex: 1, minWidth: 0 }]} />
        </View>
        <Pressable accessibilityRole="button" accessibilityLabel="Refresh other members’ films" disabled={others.loading}
          onPress={others.reload} style={s.refreshButton}>
          {others.loading ? <ActivityIndicator size="small" color={C.accent} /> : <Icon name="refresh-cw" size={16} color={C.text} />}
        </Pressable>
      </View>
    </View>
    {others.failed && <View accessibilityRole="alert" style={[s.row, { marginBottom: 22 }]}>
      <Icon name="alert-circle" size={16} color={C.pink} />
      <Text style={[s.smallMuted, { color: C.pink, flex: 1 }]}>Couldn’t load other members’ films.</Text>
      <Button small label="Try again" onPress={others.reload} />
    </View>}
    <View style={[s.movieGrid, { columnGap: width >= 1050 ? '2.5%' : width > 650 ? '3%' : '4%' }]}>
      {films.map(movie => {
        const shared = otherIds.has(movie.id);
        const saved = mineIds.has(movie.id);
        const label = shared ? savedByLabel(saved) : saved ? 'Saved by you' : 'Watched';
        return <Pressable key={movie.id} accessibilityRole="button" accessibilityLabel={`Details about ${movie.title}. ${label}`}
          onPress={() => onDetails(movie)} style={[s.savedMovie, { width: width >= 1050 ? '23%' : width > 650 ? '31%' : '48%' }]}>
          <View>
            <Artwork movie={movie} style={s.savedPoster} />
            <View style={s.savedRating}><Icon name="star" size={11} color={C.accent} /><Text style={s.savedRatingText}>{ratingText(movie)}</Text></View>
            {shared && <View style={s.posterBadge}><SavedByBadge mine={saved} /></View>}
          </View>
          <Text numberOfLines={2} style={s.savedTitle}>{movie.title}</Text>
          <Text style={s.smallMuted}>{movieMeta(movie)}</Text>
        </Pressable>;
      })}
    </View>
    {!films.length && !(includesOthers && (others.loading || others.failed)) && <View style={s.listEmpty}>
      <Icon name={query ? 'search' : filter === 'others' ? 'users' : 'bookmark'} size={38} color={C.accent} />
      <Text style={[s.sectionTitle, { textAlign: 'center' }]}>{query ? 'No films found' : filter === 'others' ? 'No saves from others yet'
        : filter === 'watched' ? 'No watched films yet' : 'Your next movie night starts here.'}</Text>
      <Text style={s.emptySearchText}>{query ? 'Try another title.' : filter === 'others' ? 'Films saved by other members will appear here.'
        : filter === 'watched' ? 'Mark films as seen to keep track of what you’ve watched.' : 'Like a film in Discover to save it for later.'}</Text>
      {!query && filter !== 'others' && <Button label="Discover films" primary onPress={onDiscover} />}
    </View>}
  </>;
}

function ActionButton({ icon, label, color, fill, large, disabled, onPress }: { icon: IconName; label: string; color: string; fill?: string; large?: boolean; disabled?: boolean; onPress: () => void }) {
  return <View style={s.actionWrap}><Pressable accessibilityRole="button" accessibilityLabel={label} disabled={disabled} onPress={onPress} style={({ pressed }) => [s.actionCircle, large && s.actionLarge, fill ? { backgroundColor: fill, borderColor: fill } : {}, disabled && { opacity: .3 }, pressed && !disabled && { transform: [{ scale: 1.07 }] }]}><Icon name={icon} size={large ? 28 : 20} color={color} /></Pressable><Text style={s.actionLabel}>{label}</Text></View>;
}

function PreferenceForm({ preferences, genres, busy, onSave }: { preferences: Preferences; genres: string[]; busy: boolean; onSave: (value: Preferences) => void }) {
  const [draft, setDraft] = useState(preferences);
  useEffect(() => setDraft(preferences), [preferences]);
  return <View><Text style={s.formTitle}>What are you in the mood for?</Text><Text style={s.panelDescription}>Choose a few genres, or leave them all open.</Text><View style={s.chips}>{genres.map(genre => <Chip key={genre} text={genre} selected={draft.genres.includes(genre)} onPress={() => setDraft({ ...draft, genres: draft.genres.includes(genre) ? draft.genres.filter(g => g !== genre) : [...draft.genres, genre] })} />)}</View><Text style={s.formLabel}>HOW MUCH TIME DO YOU HAVE?</Text><View style={s.chips}>{[{ text: 'Any length', value: 240 }, { text: 'Under 2 hours', value: 120 }, { text: '90 minutes', value: 90 }].map(option => <Chip key={option.value} text={option.text} selected={draft.max_runtime === option.value} onPress={() => setDraft({ ...draft, max_runtime: option.value })} />)}</View><Text style={s.formLabel}>MINIMUM RATING</Text><View style={s.chips}>{[{ text: 'Surprise me', value: 0 }, { text: '7+ · Great picks', value: 7 }, { text: '8+ · The favourites', value: 8 }].map(option => <Chip key={option.value} text={option.text} selected={draft.min_rating === option.value} onPress={() => setDraft({ ...draft, min_rating: option.value })} />)}</View><View style={[s.row, { marginTop: 32, flexWrap: 'wrap' }]}><Button label={busy ? 'Saving…' : 'Find my films'} primary icon="arrow-right" disabled={busy} onPress={() => onSave(draft)} /><Button label="Clear filters" disabled={busy} onPress={() => setDraft({ genres: [], min_rating: 0, max_runtime: 240 })} /></View></View>;
}

const s = StyleSheet.create({
  filmSearch: { flexDirection: 'row', gap: 10, marginBottom: 22 },
  searchSummary: { flexDirection: 'row', alignItems: 'center', gap: 10, marginBottom: 22 },
  emptySearchText: { color: C.muted, fontSize: 14, lineHeight: 23, textAlign: 'center' },
  root: { flex: 1, backgroundColor: C.bg }, shell: { flex: 1, flexDirection: 'row' }, main: { flex: 1, minWidth: 0 },
  sidebar: { width: 232, borderRightWidth: 1, borderColor: C.line, paddingHorizontal: 22, paddingTop: 34, paddingBottom: 24, backgroundColor: '#141517' },
  brand: { flexDirection: 'row', alignItems: 'center', gap: 10, marginBottom: 55, paddingLeft: 10 }, brandMark: { backgroundColor: C.accent, width: 38, height: 38, borderRadius: 12, alignItems: 'center', justifyContent: 'center' }, brandText: { color: C.text, fontSize: 34, fontWeight: '800', letterSpacing: -1.6 },
  navCaption: { color: '#737478', fontSize: 9, fontWeight: '700', letterSpacing: 1.8, marginBottom: 18, marginLeft: 14 }, nav: { gap: 7 }, navItem: { flexDirection: 'row', alignItems: 'center', paddingVertical: 15, paddingHorizontal: 15, borderRadius: 10, gap: 12 }, navSelected: { backgroundColor: '#252a1d' }, navLabel: { color: '#a5a5aa', fontWeight: '500', fontSize: 13 }, count: { marginLeft: 'auto', flexDirection: 'row', alignItems: 'center', gap: 4, backgroundColor: '#30312d', paddingHorizontal: 7, paddingVertical: 2, borderRadius: 5 }, countText: { color: C.muted, fontSize: 11 },
  comingNext: { marginTop: 46, padding: 17, borderWidth: 1, borderColor: C.line, borderRadius: 12, backgroundColor: '#1b1c1d' }, comingLabel: { color: '#dcddd3', fontSize: 12, fontWeight: '600' }, comingText: { color: C.muted, fontSize: 12, lineHeight: 19, marginVertical: 13 },
  profile: { borderTopWidth: 1, borderColor: C.line, paddingTop: 22, flexDirection: 'row', alignItems: 'center', gap: 10 }, avatar: { width: 34, height: 34, borderRadius: 17, backgroundColor: '#2a3020', alignItems: 'center', justifyContent: 'center' }, profileName: { color: C.text, fontSize: 12, marginBottom: 5 }, onlineDot: { width: 6, height: 6, borderRadius: 3, backgroundColor: C.accent },
  topbar: { minHeight: 80, borderBottomWidth: 1, borderColor: C.line, paddingHorizontal: 42, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12 }, topbarTitle: { color: C.text, fontSize: 12, fontWeight: '600' }, topbarSlash: { color: '#46474c', marginHorizontal: 8 }, soloPill: { flexDirection: 'row', alignItems: 'center', gap: 8, borderWidth: 1, borderColor: C.line, borderRadius: 20, paddingHorizontal: 13, paddingVertical: 8 }, soloText: { color: '#c4c6bf', fontSize: 10 }, row: { flexDirection: 'row', alignItems: 'center', gap: 9 }, smallMuted: { color: C.muted, fontSize: 11, lineHeight: 16 }, muted: { color: C.muted, fontSize: 14, lineHeight: 23 },
  content: { paddingHorizontal: 42, paddingTop: 34, paddingBottom: 24, maxWidth: 1280, width: '100%', alignSelf: 'center', flexGrow: 1 }, pageHeading: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12, marginBottom: 35 }, eyebrow: { color: '#b7bf9f', fontSize: 9, fontWeight: '700', letterSpacing: 2 }, tinyLine: { width: 18, height: 1, backgroundColor: C.accent }, heading: { color: C.text, fontSize: 36, letterSpacing: -1.4, fontWeight: '600', marginTop: 11, marginBottom: 8 },
  button: { borderWidth: 1, borderColor: '#37383c', borderRadius: 8, paddingHorizontal: 17, paddingVertical: 13, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 9, alignSelf: 'flex-start', backgroundColor: '#1c1d20' }, primaryButton: { backgroundColor: C.accent, borderColor: C.accent }, buttonText: { color: C.text, fontWeight: '600', fontSize: 12 },
  discovery: { flexDirection: 'row', gap: 38, alignItems: 'flex-start' }, deckColumn: { flex: 1, alignItems: 'center', minWidth: 0, width: '100%' }, deck: { marginTop: 3, marginBottom: 26 }, ghostCard: { ...StyleSheet.absoluteFillObject, backgroundColor: '#22242a', borderRadius: 20, margin: 2, borderWidth: 1, borderColor: '#3a3b3b' }, movieCard: { flex: 1, borderRadius: 18, overflow: 'hidden', backgroundColor: '#3a474b', borderWidth: 1, borderColor: '#555a56', shadowColor: '#000', shadowOffset: { width: 0, height: 15 }, shadowOpacity: .3, shadowRadius: 24 }, cardTop: { flexDirection: 'row', justifyContent: 'space-between', padding: 18 }, forYouPill: { backgroundColor: '#111613cc', paddingHorizontal: 10, paddingVertical: 7, borderRadius: 6, flexDirection: 'row', alignItems: 'center', gap: 6 }, forYouText: { fontSize: 8, color: '#e7ecd9', letterSpacing: 1, fontWeight: '700' }, rating: { flexDirection: 'row', gap: 5, backgroundColor: '#101113c9', paddingHorizontal: 9, paddingVertical: 6, borderRadius: 6, alignItems: 'center' }, ratingText: { color: C.text, fontSize: 12, fontWeight: '600' }, cardBottom: { position: 'absolute', left: 24, right: 24, bottom: 19 }, cardReason: { color: '#d2dda9', fontSize: 10, marginBottom: 9 }, movieTitle: { color: '#fff', fontSize: 39, letterSpacing: -1.4, fontWeight: '700', lineHeight: 44 }, movieMeta: { color: '#d3d2cc', fontSize: 11, lineHeight: 20, marginTop: 10 }, cardDivider: { height: 1, backgroundColor: '#ffffff29', marginTop: 17, marginBottom: 10 }, cardFooter: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }, director: { color: '#b4b4b3', fontSize: 10, flex: 1 }, infoButton: { padding: 6 }, swipeStamp: { position: 'absolute', top: 100, padding: 12, borderWidth: 3, borderRadius: 5 }, stampText: { fontSize: 27, fontWeight: '900' },
  actions: { flexDirection: 'row', alignItems: 'center', gap: 22 }, actionWrap: { alignItems: 'center', gap: 9 }, actionCircle: { borderWidth: 1, borderColor: '#37383d', backgroundColor: '#1c1d21', width: 47, height: 47, borderRadius: 25, alignItems: 'center', justifyContent: 'center' }, actionLarge: { width: 63, height: 63, borderRadius: 32 }, actionLabel: { color: '#939395', fontSize: 10 }, hint: { color: '#6e7077', fontSize: 10 }, key: { color: '#939399', fontSize: 9, borderWidth: 1, borderColor: C.line, borderRadius: 4, paddingHorizontal: 5, paddingVertical: 2 },
  rightColumn: { width: 266, paddingTop: 5 }, tasteCard: { padding: 23, borderWidth: 1, borderColor: C.line, borderRadius: 13, backgroundColor: '#191b1d' }, panelTitle: { color: '#e0e0da', fontSize: 13, fontWeight: '600' }, panelDescription: { color: C.muted, fontSize: 12, lineHeight: 20, marginTop: 9, marginBottom: 19 }, chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 }, chip: { paddingHorizontal: 12, paddingVertical: 9, borderWidth: 1, borderColor: '#37383c', borderRadius: 7, flexDirection: 'row', alignItems: 'center', gap: 6, backgroundColor: '#1f2124' }, chipSelected: { borderColor: '#626f3b', backgroundColor: '#2a301f' }, chipText: { color: '#bfc0bd', fontSize: 11 }, accentLink: { color: C.accent, fontSize: 11 }, nextSection: { paddingTop: 28 }, nextMovie: { flexDirection: 'row', alignItems: 'center', gap: 12, marginTop: 17 }, miniPoster: { width: 43, height: 61, borderRadius: 5 }, nextTitle: { fontSize: 12, color: '#d8d9d6', lineHeight: 17, fontWeight: '500' }, nextMeta: { color: '#787a80', fontSize: 10, marginTop: 5 }, tasteNote: { flexDirection: 'row', alignItems: 'flex-start', gap: 10, marginTop: 24, borderTopWidth: 1, borderColor: C.line, paddingTop: 20 }, noteText: { color: '#787b7e', fontSize: 11, lineHeight: 18, flex: 1 },
  footer: { marginTop: 42, paddingTop: 18, borderTopWidth: 1, borderColor: '#242529', flexDirection: 'row', flexWrap: 'wrap', gap: 14, justifyContent: 'space-between', alignItems: 'center' }, footerText: { color: '#707277', fontSize: 9, lineHeight: 16 },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 20, padding: 30 }, sectionTitle: { color: C.text, fontSize: 22, fontWeight: '600', letterSpacing: -.5 }, emptyDeck: { flex: 1, borderRadius: 18, borderWidth: 1, borderColor: C.line, padding: 30, alignItems: 'center', justifyContent: 'center', gap: 20, backgroundColor: C.panel }, emptyIcon: { padding: 20, borderRadius: 45, backgroundColor: '#29311d' },
  mobileNav: { flexDirection: 'row', borderTopWidth: 1, borderColor: C.line, backgroundColor: '#17181b', paddingTop: 11, paddingBottom: 12 }, mobileNavItem: { flex: 1, alignItems: 'center', gap: 5 }, mobileNavLabel: { color: C.muted, fontSize: 10 },
  toast: { position: 'absolute', bottom: 25, alignSelf: 'center', maxWidth: '90%', backgroundColor: '#292d23', borderWidth: 1, borderColor: '#4b5838', borderRadius: 12, paddingHorizontal: 20, paddingVertical: 15, flexDirection: 'row', gap: 10, alignItems: 'center', shadowColor: '#000', shadowRadius: 10, shadowOpacity: .25 }, toastText: { color: C.text, fontSize: 12, flexShrink: 1 }, errorBanner: { margin: 15, padding: 15, backgroundColor: '#3a2329', borderRadius: 8, flexDirection: 'row', alignItems: 'center', gap: 10 },
  modalBackdrop: { flex: 1, backgroundColor: '#000000b8', alignItems: 'center', justifyContent: 'center', padding: 20 }, modalPanel: { width: '100%', maxWidth: 540, maxHeight: '90%', backgroundColor: C.panel, borderRadius: 18, padding: 28, borderWidth: 1, borderColor: '#3a3b3f', overflow: 'hidden' }, modalHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 24 }, closeButton: { width: 35, height: 35, alignItems: 'center', justifyContent: 'center', borderRadius: 20, backgroundColor: '#292a2e' }, formTitle: { fontSize: 16, color: C.text, fontWeight: '500' }, formLabel: { fontSize: 9, letterSpacing: 1.5, fontWeight: '600', color: '#aaaaad', marginTop: 30, marginBottom: 13 },
  detailHero: { height: 285, overflow: 'hidden' }, detailClose: { position: 'absolute', top: 15, right: 15 }, detailHeroText: { position: 'absolute', bottom: 14, left: 28, right: 28 }, detailTitle: { color: C.text, fontSize: 32, letterSpacing: -1, fontWeight: '700' }, detailBody: { padding: 28, paddingTop: 5 }, tagline: { color: '#c2cba9', fontStyle: 'italic', fontSize: 13, marginTop: 23, lineHeight: 21 }, overview: { color: '#b9b9bd', fontSize: 14, lineHeight: 24, marginTop: 15, marginBottom: 10 }, detailLabel: { color: '#73767a', letterSpacing: 1.5, fontSize: 9, marginTop: 20 }, detailValue: { color: '#dddcd7', marginTop: 6, fontSize: 12, lineHeight: 20 },
  listTools: { flexDirection: 'row', flexWrap: 'wrap', gap: 14, justifyContent: 'space-between', alignItems: 'center', marginBottom: 26 },
  listFilters: { flexDirection: 'row', alignItems: 'stretch', gap: 6 },
  listFilter: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, paddingVertical: 11, paddingHorizontal: 13, borderRadius: 8, borderWidth: 1, borderColor: C.line, backgroundColor: C.panel },
  compactFilter: { flex: 1, flexDirection: 'column', gap: 4, paddingVertical: 9, paddingHorizontal: 2 },
  filterLabel: { color: C.text, fontSize: 12, fontWeight: '500', textAlign: 'center' },
  filterCount: { color: C.muted, fontSize: 11, fontWeight: '600' },
  refreshButton: { width: 40, height: 40, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: C.line, borderRadius: 8, backgroundColor: C.panel },
  posterBadge: { position: 'absolute', left: 8, right: 8, bottom: 8, alignItems: 'flex-start' },
  savedBadge: { alignSelf: 'flex-start', flexDirection: 'row', alignItems: 'center', gap: 5, paddingVertical: 6, paddingHorizontal: 9, borderRadius: 6, maxWidth: '100%' },
  savedBadgeText: { color: C.bg, fontSize: 11, fontWeight: '700', flexShrink: 1 },
  searchBox: { flexDirection: 'row', alignItems: 'center', gap: 9, paddingHorizontal: 13, borderWidth: 1, borderColor: C.line, borderRadius: 8, backgroundColor: C.panel },
  searchInput: { color: C.text, fontSize: 12, paddingVertical: 12, width: 170, outlineWidth: 0 } as any,
  movieGrid: { flexDirection: 'row', flexWrap: 'wrap', rowGap: 20 },
  savedMovie: { marginBottom: 10 },
  savedPoster: { width: '100%', aspectRatio: 2 / 3, borderRadius: 10 },
  savedRating: { position: 'absolute', top: 10, right: 10, backgroundColor: '#101113dd', padding: 6, borderRadius: 5, flexDirection: 'row', alignItems: 'center', gap: 4 },
  savedRatingText: { color: C.text, fontSize: 10 },
  savedTitle: { color: C.text, fontSize: 14, lineHeight: 20, fontWeight: '500', marginTop: 12, marginBottom: 4 },
  listEmpty: { paddingVertical: 80, gap: 20, alignItems: 'center' },
  statsRow: { flexDirection: 'row', gap: 12, marginBottom: 30 }, stat: { backgroundColor: C.panel, borderColor: C.line, borderWidth: 1, borderRadius: 12, padding: 18, flex: 1, gap: 10 }, statValue: { fontSize: 32, fontWeight: '600', color: C.text }, preferencesPanel: { padding: 26, backgroundColor: C.panel, borderWidth: 1, borderColor: C.line, borderRadius: 12 }, deviceNote: { flexDirection: 'row', gap: 15, marginTop: 30, maxWidth: 640 }, artFallback: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 20, gap: 12 }, fallbackTitle: { color: '#ffffffbb', fontSize: 18, textAlign: 'center', fontWeight: '600' },
});


