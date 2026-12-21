/* Dictionnaire anglais : clé = texte français tel qu'il est écrit dans le code. */
import A from "./en_a";
import B from "./en_b";
import C from "./en_c";

const EN: Record<string, string> = { ...A, ...B, ...C };
export default EN;
