import React from 'react';

import VerifyRow from './VerifyRow';


const VerifySession = ({ session }) => {
    const letters = ['A', 'B' , 'C', 'D', 'E', 'F', 'G'];
    const lettersUsed = letters.slice(0, session.archersPerBoss);

    let resultsOptions = null;

    const displayBosses = session.targetList.map((target) => {
        const blocks = lettersUsed.map((letter, index) => {
            if (target.archers[letter]) {
                if (!resultsOptions) {
                    resultsOptions = target.archers[letter].score.round.resultsOptions;
                }
                let bossEnd = true;
                lettersUsed.slice(index + 1, lettersUsed.length).forEach((letter) => {
                    if (target.archers[letter]) {
                        bossEnd  = false;
                    }
                });
                return (
                    <VerifyRow key={ letter } target={ `${target.number}${letter}` } archer={ target.archers[letter] } bossEnd={ bossEnd } />
                );
            }
        });
        return [blocks];
    });

    return <>
        <h3>{ session.sessionTime }</h3>
        <table className="table table--verify">
            <thead>
                <tr>
                    <th>T.</th>
                    <th>Archer</th>
                    <th>Score</th>
                    { resultsOptions.hasHits && <th>Hits</th> }
                    { resultsOptions.hasElevens && <th>11s</th> }
                    { resultsOptions.hasXs && !archer.score.round.resultsOptions.xsAre10s && <th>Xs</th> }
                    { resultsOptions.hasGolds && resultsOptions.gold9s && <th>Golds</th> }
                    { resultsOptions.hasGolds && !resultsOptions.gold9s && <th>10s</th> }
                    { resultsOptions.hasXs && archer.score.round.resultsOptions.xsAre10s && <th>Xs</th> }
                </tr>
            </thead>
            <tbody>
                { displayBosses }
            </tbody>
        </table>
    </>;
};

export default VerifySession;
